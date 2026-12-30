# Deployment — Digital FPA Inspection System

Production deployment guide: network topology, DB least privilege
(SEC-FPA-007), TLS (SEC-FPA-008), first-admin bootstrap (SEC-FPA-011),
container/CI hardening (SEC-FPA-034). Backup/restore, upgrade and rollback
live in [DEVOPS.md](DEVOPS.md). No production deploy has been performed
from this repo yet; Docker runtime verification is **Blocked** on the
authoring machine (no Docker) — the commands below are the verification
path on the target host.

## Network topology (loopback HTTP by default; HTTPS explicit)

```
  browser / mobile ──►  host TLS proxy ──► web (nginx, non-root) 127.0.0.1:8080
                        OR docker-compose.tls.yml: web 80→redirect, 443→8443
                              │  /api/ reverse proxy (web/nginx*.conf)
                              ▼
                        api (uvicorn, non-root) :8000  expose only, NOT published
                              │  fpa_app (DML only)
                              ▼
                        db (postgres) :5432  NOT published
                        migrate (one-shot, fpa_migrator) runs before api
```

| Service | Host port (base compose) | Reachable from |
|---|---|---|
| `web` | `127.0.0.1:8080` → container 8080 | host loopback only (TLS proxy in front) |
| `web` + TLS override | `80` (redirect) + `443` | anyone who can reach the host, HTTPS only |
| `api` | none (`expose: 8000`) | Compose network only, as `api:8000` |
| `db`, `migrate` | none | Compose network only |

Rules: never publish plain HTTP on a public interface, never add `ports:`
to `api`/`db`/`migrate`, and point the mobile app at the HTTPS web origin
(`EXPO_PUBLIC_API_URL=https://fpa.example.com/api/v1`). Firewall: inbound
443 (+80 redirect) only with the TLS override; verify with `ss -tlnp`.

## Database least privilege (SEC-FPA-007)

| Role | Used by | Rights |
|---|---|---|
| `fpa` (bootstrap superuser) | init + break-glass only | everything — nothing at runtime connects as it |
| `fpa_migrator` | one-shot `migrate` service | DDL, owns schema objects |
| `fpa_app` | `api` | DML on all tables; **`audit_logs` INSERT/SELECT only** (append-only) |
| `fpa_backup` | `scripts/backup.sh` | read-only (`pg_read_all_data`) |

Roles/default-privileges are created by `scripts/db-init/01-roles.sh`
(auto-runs on first init of an **empty** volume). For an **existing**
volume (created before this change, tables owned by the superuser), run it
once manually — it is idempotent and transfers table/sequence/view
ownership to `fpa_migrator`:

```bash
docker compose up -d db
docker compose exec db sh /docker-entrypoint-initdb.d/01-roles.sh
```

Every deploy, `migrate` runs `alembic upgrade head` as `fpa_migrator`,
then `scripts/apply_db_grants.py` re-applies grants (covers new tables;
re-revokes UPDATE/DELETE/TRUNCATE on `audit_logs` for `fpa_app`). `api`
waits for `migrate` to complete and itself has no DDL rights. Verify on
the host after first deploy:

```bash
docker compose exec db psql -U fpa -d fpa -c "\du" \
  -c "SELECT has_table_privilege('fpa_app','audit_logs','UPDATE') AS app_can_update_audit, has_table_privilege('fpa_app','audit_logs','INSERT') AS app_can_insert_audit;"
# expect: app_can_update_audit = f, app_can_insert_audit = t
```

## Required environment variables

Copy `.env.example` to `.env`, `chmod 600 .env`, replace every `change-me`
value (including the three least-privilege role passwords).
Compose fails fast if any required secret is unset. Generate each with
`openssl rand -hex 32`; never reuse one password across roles.

| Var | Required | Notes |
|---|---|---|
| `POSTGRES_PASSWORD` | yes | Bootstrap superuser `fpa` (init/break-glass only). |
| `FPA_MIGRATOR_PASSWORD` | yes | `migrate` service (DDL). |
| `FPA_APP_PASSWORD` | yes | `api` runtime role (DML, audit append-only). |
| `FPA_BACKUP_PASSWORD` | yes | Read-only backup role; also used by `scripts/backup.sh` on the host. |
| `JWT_SECRET` | yes | ≥32 random chars. Rotating invalidates all access tokens. |
| `APP_ENV` | yes, `production` | Compose defaults to `production`; set explicitly. |
| `CORS_ORIGINS` | yes in prod | Public HTTPS origin, e.g. `https://fpa.example.com`. Base-compose default is the loopback origin for local evaluation only. |
| `SEED_DEMO_USERS` | **must be unset/0** | Demo accounts are refused in production by the app and by the bootstrap CLI. |
| `TLS_CERT_DIR` | TLS override only | Dir with `fullchain.pem` + `privkey.pem` (key 600, outside repo). Default `/etc/fpa-certs`. |
| `WEB_HTTP_PORT` | optional | Loopback host port for `web` (default 8080). |

## Deploy

```bash
git clone <repo> && cd digital-fpa-inspection-system
cp .env.example .env   # fill all secrets above, chmod 600 .env
docker compose config  # validate YAML + interpolation (fails if secrets unset)
docker compose up -d --build
docker compose ps      # db/api/web healthy; migrate exited (0)
curl -f http://127.0.0.1:8080/api/v1/health   # nginx -> api, loopback
```

## First Administrator (SEC-FPA-011)

No default admin exists and demo users are refused in production. After
the first `api` start (roles seeded), create the one-time Administrator —
the CLI refuses if any Administrator already exists, refuses demo
usernames, requires a ≥14-char password (env/prompt, never argv), and
forces a password change at first login:

```bash
export BOOTSTRAP_ADMIN_PASSWORD='...'   # from your password manager
docker compose run --rm -v "$PWD/scripts:/scripts:ro" \
  -e BOOTSTRAP_ADMIN_USERNAME=<name> -e BOOTSTRAP_ADMIN_FULL_NAME="<name>" \
  -e BOOTSTRAP_ADMIN_PASSWORD api python /scripts/bootstrap_admin.py
unset BOOTSTRAP_ADMIN_PASSWORD
```

Further admins are created in-app by that Administrator.

## TLS termination (SEC-FPA-008)

### Option A — external reverse proxy (recommended)

Caddy/nginx/Traefik on the host terminates HTTPS and proxies to the
loopback bind (base compose already binds `127.0.0.1:8080`):

```
fpa.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

The proxy **must** set HSTS (`Strict-Transport-Security: max-age=31536000;
includeSubDomains`) — the plain-HTTP nginx config deliberately does not.
Set `CORS_ORIGINS=https://fpa.example.com`.

### Option B — certificates in the web nginx (shipped override)

`web/nginx-tls.conf` (TLS 1.2+, HSTS on every location, HTTP→HTTPS
redirect, same CSP/headers as `nginx.conf`) + `docker-compose.tls.yml`
(replaces the loopback bind with public 80/443; requires Compose ≥ 2.24
for `!override`):

```bash
TLS_CERT_DIR=/etc/fpa-certs \
docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build
curl -I https://fpa.example.com/        # HSTS + CSP present
curl -I http://fpa.example.com/         # 301 -> https
```

Renewal: replace the mounted cert files, `docker compose ... restart web`.

## Security headers / CSP (SEC-FPA-009)

`web/nginx.conf` and `web/nginx-tls.conf` set CSP + nosniff/frame/referrer/
permissions/COOP headers, repeated in **every** location (nginx
`add_header` inheritance: a location with any `add_header` inherits none
from the server block). CSP is SPA-compatible: same-origin scripts only,
`style-src 'unsafe-inline'` for React style attributes, `img-src data:
blob:` for favicon/photo previews, no external origins. Keep the two
files in sync when headers change.

## Container / CI hardening (SEC-FPA-034)

- `api`/`web` run non-root (`appuser`/`nginx`, high ports), `read_only`
  rootfs + tmpfs, `cap_drop: ALL`, `no-new-privileges`. `db` keeps the
  postgres entrypoint (volume ownership) with `no-new-privileges`.
- Base images are exact-version pinned. **Digest pinning** (do on a
  networked machine before production, record the result in the release
  notes): `docker buildx imagetools inspect python:3.12.7-slim` (likewise
  node/nginx/postgres/alpine), then change `FROM`/`image:` to
  `name:tag@sha256:<digest>`. Dependabot (`.github/dependabot.yml`)
  proposes pip/npm/docker/github-actions updates weekly as PRs — CI must
  pass, lockfiles reviewed, never auto-merge.
- **Action SHA pinning**: CI actions are major-tag pinned; before a
  production release pin each to a full commit SHA
  (`uses: actions/checkout@<sha> # v4.x.y`).
- CI (`.github/workflows/ci.yml` — pushing workflow changes needs a
  token with `workflow` scope; without the file on the branch, two
  backend tests fail and no CI runs at all): backend/web/mobile tests
  + audits, fresh-SQLite and fresh-PostgreSQL Alembic upgrade with
  drift/integrity/FK checks, UAT sandbox seed smoke, Docker builds +
  non-root/port gates + Trivy, and a `security` job (gitleaks, bandit,
  script syntax/dry-runs). Trivy/gitleaks/bandit steps are
  non-blocking until their first baseline is triaged; then remove
  `|| true`/`continue-on-error` to gate.

## Local debugging override (loopback API access)

`docker-compose.local.yml` binds the API to `127.0.0.1:8000` for same-host
debugging only. It is deliberately not named `docker-compose.override.yml`
(never auto-loaded). Never use it on a production/shared host.
