# Dependency Audit — Digital FPA Inspection System

Date: 2026-12-26 · Branch: `feat/complete-system`

## Python lockfile (done)

`backend/requirements.lock.txt` generated from the tested `backend/.venv`
(`.venv/bin/python -m pip freeze`, 43 pinned packages incl. transitive).
`requirements.txt` / `requirements-dev.txt` keep lower bounds for humans;
the lockfile is the exact tested set. Regenerate after dependency changes.

## pip-audit (run locally 2026-12-26)

Command: `cd backend && .venv/bin/python -m pip_audit -r requirements.lock.txt`

Result: **1 known vulnerability in 1 package**

| Package | Version | ID | Fix versions |
|---|---|---|---|
| pillow | 13.0.0 | CVE-2026-137940 | none published yet (13.0.0 is latest) |

Action: **reported, not fixable today** — no fixed Pillow release exists.
Pillow is a transitive dependency (reportlab). Mitigation already in place:
photo uploads are magic-byte validated and quarantined before processing
(see docs/SECURITY-AUDIT.md). Re-check on every release; upgrade Pillow as
soon as a fixed version ships. All other 42 pinned packages: no known vulns.

## npm audit (web + mobile) — blocked on this machine

`npm audit` in `web/` and `mobile/` fails here: registry policy returns
`403 Forbidden ... policy_denied` for the audit endpoint. This is an
environment restriction, not a clean result — **do not read as "0 vulns"**.
CI must run `npm audit` for both; staging/release checklist keeps this gate.

## Release gate

- [ ] Pillow CVE-2026-137940: upgrade when fix ships, re-run pip-audit
- [ ] npm audit clean (or triaged) in CI for web + mobile before production
