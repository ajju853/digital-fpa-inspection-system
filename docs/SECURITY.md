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
| File/photo | malware upload, path traversal, oversized, unauthorized download | Type whitelist + magic bytes + 10MB cap + quarantine, server-generated object keys, authorized download only, nosniff |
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

## Residual risks / deployment requirements
- TLS must terminate at reverse proxy/load balancer in production (HSTS set).
- Postgres: restrict audit_logs to INSERT/SELECT for app role; nightly
  backups off-host; restore rehearsal quarterly.
- Photo storage: private bucket/volume, lifecycle tiering; antivirus scan
  hook recommended before go-live.
- Push notifications sandbox only; real push needs provider + approval.
- Rate limiting is per-process in-memory for login; multi-instance deploy
  needs Redis/shared limiter.
- Demo users must be disabled in production (SEED_DEMO_USERS unset) and all
  passwords rotated; JWT_SECRET >= 32 random chars.
- Dependency audit in CI; review findings before release.
