# Security audit (Phase 10) — 2026-12-26

Scope: backend API (OWASP API Top 10 mapping), local verification via test suite.

| Risk | Control | Evidence |
|---|---|---|
| Broken object-level auth (BOLA) | Own-scope for Inspector; 404 no existence leak | test_own_scope_visibility |
| Broken authentication | Argon2id, 15-min JWT, refresh rotation + reuse family revoke, lockout, login rate limit | test_refresh_rotation_and_reuse_detection, test_auth_failures_and_rbac |
| Broken function-level auth | Permission registry enforced per route; contract meta-test: every route requires auth except public list | test_protected_routes_require_auth, RBAC tests |
| Mass assignment | Pydantic schemas whitelist fields; status never client-set | schemas.py; submit ignores client status |
| File upload abuse | Type whitelist + magic-byte check + 10MB cap + quarantine + audited | test_photo_upload_flow_and_magic_bytes |
| Spreadsheet formula injection | Cells prefixed when starting = + - @ | reports._safe |
| SQL injection | SQLAlchemy parameterized queries only | code review |
| Security headers | nosniff, DENY frame, no-referrer, request-id | test_security_headers |
| Audit | Append-only audit_logs for auth, master data, inspection lifecycle, reviews, reports, settings | test_reports_dashboard_audit_sync |
| Secrets | Env-based JWT_SECRET/DB password; .env.example only; no secrets in repo | docker-compose.yml |
| QR payload | Opaque UUID + checksum, revocable, no sensitive data | test_qr_validate |

Open / Partial: Postgres role-level audit INSERT-only grant (deployment step),
TLS termination at reverse proxy (deployment), push notifications sandbox only
(no paid service), Docker runtime verification Blocked on this machine.
