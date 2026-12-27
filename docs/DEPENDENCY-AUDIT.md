# Dependency Audit — Digital FPA Inspection System

Date: 2026-12-26 · Branch: `feat/complete-system`

## Python lockfile (done)

`backend/requirements.lock.txt` generated from the tested `backend/.venv`
(`.venv/bin/python -m pip freeze`, 43 pinned packages incl. transitive).
`requirements.txt` / `requirements-dev.txt` keep lower bounds for humans;
the lockfile is the exact tested set. Regenerate after dependency changes.

## pip-audit (run locally 2026-12-26; re-verified 2026-12-27, SEC-FPA-012)

Command: `cd backend && .venv/bin/python -m pip_audit -r requirements.runtime.lock.txt`

Result (both runs): **1 known vulnerability in 1 package**

| Package | Version | ID | Fix versions |
|---|---|---|---|
| pillow | 13.0.0 | CVE-2026-137940 | none published yet (13.0.0 is latest on PyPI, re-checked 2026-12-27; fix announced for 13.1.0) |

Action: **blocked upstream** — no fixed Pillow release exists to upgrade
to. Pillow is a direct dependency (upload decode-verify) and a reportlab
transitive. Exploitability here: CVE-2026-137940 is an integer overflow
in Pillow's `ImageMath` divide/modulo on a mode-I image containing
INT32_MIN (crafted TIFF) with a -1 operand. Neither precondition is
reachable in this service:

- Uploads are allowlisted to JPEG/PNG/WebP and magic bytes are checked
  **before** Pillow is invoked (`backend/app/upload_validation.py`), so
  TIFF bytes are rejected without reaching a Pillow decoder; invalid
  evidence is quarantined, never promoted to READY.
- Nothing in the codebase calls `ImageMath` (grep-verified).
- Decode is bounded by a 64 MP pixel cap and the 10 MB upload cap.

CI gate (SEC-FPA-012): `pip-audit` is now **blocking** in
`.github/workflows/ci.yml` with exactly one waiver,
`--ignore-vuln CVE-2026-137940`; any other finding fails CI. `npm audit
--audit-level=high` (web + mobile) is likewise blocking. Remove the
waiver and upgrade Pillow in both lockfiles the moment 13.1.0 ships,
then re-run pip-audit clean. Re-check on every release regardless.
All other pinned packages: no known vulns.

## npm audit (web + mobile) — blocked on this machine

`npm audit` in `web/` and `mobile/` fails here: registry policy returns
`403 Forbidden ... policy_denied` for the audit endpoint. This is an
environment restriction, not a clean result — **do not read as "0 vulns"**.
CI must run `npm audit` for both; staging/release checklist keeps this gate.

## Release gate

- [ ] Pillow CVE-2026-137940 (blocked upstream, waived in CI): upgrade to 13.1.0+ when it ships, remove the CI waiver, re-run pip-audit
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
