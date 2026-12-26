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

## Reproducibility hardening (FPA-QA-012, 2026-12-27)

Done:

- `npm ci || npm install` fallback removed from `web/Dockerfile` and
  both CI jobs (`.github/workflows/ci.yml`): lockfile drift now fails
  the build/CI loudly instead of silently resolving untested versions.
- Base images pinned to exact version tags instead of mutable
  major/minor tags: `python:3.12.7-slim` (backend), `node:22.14.0-alpine`
  + `nginx:1.27.3-alpine` (web), `postgres:16.6-alpine` (compose).
  Bump these deliberately in a reviewed change, not implicitly.
- Python installs already use exact-version lockfiles
  (`requirements.lock.txt` in CI, `requirements.runtime.lock.txt` in
  the image); loose `requirements.txt` is never installed by either.

Honest limitations (not done, and why):

- **No image digest pinning yet.** This machine has no Docker and no
  registry access, so real `sha256:` digests cannot be obtained or
  verified here — inventing them would break builds. Exact tags are
  the interim pin. On a networked machine, pin digests with:
  `docker buildx imagetools inspect python:3.12.7-slim` (likewise
  node/nginx/postgres), then change each `FROM`/`image:` to
  `name:tag@sha256:<digest>` and rebuild to verify.
- **No pip hash checking yet.** `--require-hashes` needs a hash for
  every distribution file pip may fetch per platform; generating a
  complete set requires network access to PyPI (e.g.
  `pip-compile --generate-hashes` from pip-tools, or `uv pip compile
  --generate-hashes`) and re-testing installs on each target
  platform. Hashes from this machine's local cache would cover only
  this platform and break others, so they were not added. Until then,
  exact-version pins + pip-audit in CI are the control; a compromised
  index could still serve a same-version artifact.
- **GitHub Actions are tag-pinned** (`actions/checkout@v4`, etc.), not
  commit-SHA-pinned, for the same offline reason. Pin SHAs when
  networked (resolve each tag, append `# vX.Y.Z` comment).
