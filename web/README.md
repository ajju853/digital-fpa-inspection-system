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
npm run dev          # http://127.0.0.1:5173 (proxies /api -> :8000)
```

If `:8000` is taken by another service, run the backend on another port and point
the proxy at it: `VITE_BACKEND_ORIGIN=http://127.0.0.1:8001 npm run dev`
(same for `npm run preview`, port 4173). `VITE_API_BASE_URL` overrides the API
base entirely (default same-origin `/api/v1`).

Windows / IPv6 note (DEF-007): `localhost` often resolves to IPv6 `::1`
first while uvicorn binds IPv4, so dev pages/proxies can stall or fail.
Use `127.0.0.1` everywhere in dev (`http://127.0.0.1:5173`, Expo web
`http://127.0.0.1:8082`, backend `http://127.0.0.1:8000`). Dev CORS
defaults allow both `localhost` and `127.0.0.1` on ports 5173/8081/8082;
production has no CORS default and refuses to boot without explicit
`CORS_ORIGINS`.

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

- Access token lives **in memory only**. The refresh token alone is kept
  in tab-scoped `sessionStorage` (never `localStorage`) so F5/reload
  restores the session; it is rotated on restore, cleared on
  logout/expiry/tab close (DEF-008). Trade-off: XSS could read
  `sessionStorage` — mitigated by React escaping, no
  `dangerouslySetInnerHTML`, and backend rotation + reuse family-revoke.
  An httpOnly refresh cookie is the preferred long-term fix and needs
  backend auth changes; full decision in `../docs/SECURITY.md`.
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
