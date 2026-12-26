# Digital FPA — Web Dashboard

Premium role-aware management portal for the Digital FPA Inspection System
(React + TypeScript + Vite, react-router, TanStack Query, Recharts).
Design/role rules: `../docs/UI-ROLE-MATRIX.md`; security: `../docs/SECURITY.md`.

## Run

```bash
# 1) Backend (from ../backend) — demo users seeded
SEED_DEMO_USERS=1 .venv/bin/uvicorn app.main:app --port 8000
# 2) Web
npm install
npm run dev          # http://localhost:5173 (proxies /api -> :8000)
```

If `:8000` is taken by another service, run the backend on another port and point
the proxy at it: `VITE_BACKEND_ORIGIN=http://localhost:8001 npm run dev`
(same for `npm run preview`, port 4173). `VITE_API_BASE_URL` overrides the API
base entirely (default same-origin `/api/v1`).

Demo users (password `ChangeMe@123`): `admin`, `qm01`, `qe01`, `inspector01`.

## Verify

```bash
npm test                                   # Vitest unit tests (permissions, API client, formatters)
npm run build                              # tsc + production build (route code-splitting)
API_BASE=http://localhost:8000/api/v1 node scripts/flow-test.mjs   # real-API end-to-end flow
WEB_BASE=http://localhost:4173 node scripts/screenshots.mjs        # milestone screenshots -> screenshots/
WEB_BASE=http://localhost:4173 node scripts/smoke.mjs              # all-route browser smoke (admin + inspector)
```

## Security notes

- Access **and** refresh tokens live **in memory only** — never
  `localStorage`/`sessionStorage` — so XSS cannot exfiltrate a persisted token.
  Refresh rotation is single-flight; a 401 rotates once and retries once.
  Trade-off: a full page reload requires sign-in again (backend has no httpOnly
  refresh cookie yet — recommended follow-up).
- No `dangerouslySetInnerHTML`; all rendering goes through React escaping.
- No secrets in the frontend. Route guards + nav hiding mirror the role matrix,
  but backend RBAC is the enforcement source of truth.
- Error toasts show the backend's user-facing message + short request ref only.

## Roles (web)

| Role | Sees |
|---|---|
| Inspector | Own inspections + notifications only |
| Quality Engineer | Dashboard, review queue, inspections, machines (read), parts, templates (draft), grades, reports, notifications |
| Quality Manager | QE + machine/QR manage, template publish/retire, users (read), audit, settings (read) |
| Administrator | Everything + user management + settings edit |
