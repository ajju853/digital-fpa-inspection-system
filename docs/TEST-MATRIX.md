# Module Test Matrix — evidence (2026-12-26)
Command: `cd backend && .venv/bin/python -m pytest tests/ -q` → **42 passed**

| Module | Test file | Tests | Covers |
|---|---|---:|---|
| Status engine (business logic) | test_status_engine.py | 10 | unconfigured→review, NG policies, grade policies, numeric limits, missing gate, duplicate/invalid barcode |
| API E2E modules | test_api.py | 13 | seed 41/20/grades, auth+RBAC, refresh rotation/reuse, QR, lifecycle, incomplete, duplicate barcode+lookup, idempotency, photos, revision, template config→auto-decision, reports/dashboard/audit/sync, own-scope |
| API contract | test_contract.py | 6 | every route response schema, OpenAPI coverage, auth on all protected routes, error envelope, permission registry=seed, security headers |
| Security attacks | test_security_attacks.py | 12 | SQLi, JWT tamper/forge/alg-none, priv-esc, mass assignment, IDOR, lockout, QR forgery/revoked, upload abuse, formula injection, XSS inert, audit chain, error leak |
| Full E2E journey | test_e2e_workflow.py | 1 | login→QR→part→3 barcodes→checkpoints→grade+photo→submit→status→QE review→dashboard→PDF+Excel→history/audit |
| DB migration | alembic upgrade head | — | 32 tables apply clean on SQLite; Postgres runtime Pending (no Docker) |
| Performance | docs/evidence/PERFORMANCE.md | 5 endpoints | p95 ≤48ms @5,000 inspections (SQLite) |
| Mobile | mobile/ (in progress) | TBD | tsc + Jest + screenshots — NOT yet Tested |
| Web | web/ (in progress) | TBD | build + Vitest + screenshots — NOT yet Tested |
