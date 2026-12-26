# DevOps Runbook — Digital FPA Inspection System

Deployment, backup/restore, health checks and rollback. No production deploy
has been performed from this repo yet; Docker runtime verification is
**Blocked** on the authoring machine (commands below are the verification
path). No paid services are required by this runbook.

## Architecture (Docker Compose)
| Service | Image/build | Port | Data |
|---|---|---|---|
| `db` | `postgres:16-alpine` | not published | volume `pgdata` |
| `api` | `backend/Dockerfile` (python:3.12-slim, non-root) | not published (`expose` only) | volume `photodata` → `/data/storage` |
| `web` | `web/Dockerfile` (node build → nginx) | 80→80 (sole public port) | static; nginx proxies `/api` → `api:8000` |
Mobile (Expo) is distributed separately (EAS/store/internal APK) and talks to
the API over HTTPS via the web origin (`https://<host>/api/v1`); it is not a
Compose service. Full topology/TLS/env guide: [DEPLOYMENT.md](DEPLOYMENT.md).

## Environment variables (names only — never commit values)
| Var | Required | Notes |
|---|---|---|
| `POSTGRES_PASSWORD` | yes (compose fails fast if unset) | strong random |
| `JWT_SECRET` | yes (compose fails fast if unset) | ≥32 random chars; rotating it invalidates all access tokens |
| `APP_ENV` | yes, `production` | compose defaults to `production` |
| `CORS_ORIGINS` | prod: set explicitly | comma list; default `http://localhost` |
| `DATABASE_URL` | set by compose | only set manually for non-Compose runs |
| `STORAGE_DIR` | set by compose/image | photo/report storage path |
| `ACCESS_TOKEN_MINUTES` / `REFRESH_TOKEN_DAYS` | optional | defaults 15 / 7 |
| `MAX_PHOTO_BYTES` | optional | default 10 MiB |
| `LOGIN_RATE_LIMIT` | optional | per minute per IP+username, in-memory |
| `SEED_DEMO_USERS` | **must be unset/0 in prod** | `1` creates demo users |
| `DEMO_USER_PASSWORD` | dev only | never in prod |
| `VITE_API_BASE_URL` | web build-time, optional | default `/api/v1` (nginx proxy) |
| `EXPO_PUBLIC_API_URL` | mobile build-time | must be HTTPS in prod |

## First deployment (single host)
```bash
git clone <repo> && cd digital-fpa-inspection-system
cp .env.example .env        # fill POSTGRES_PASSWORD + JWT_SECRET (chmod 600 .env)
docker compose config       # validate YAML + interpolation (fails if secrets unset)
docker compose up -d --build
docker compose ps           # db/api healthy, web up
curl -f http://localhost/api/v1/health   # via nginx; api has no host port
curl -I http://localhost/
```
Migrations run automatically on API start (`alembic upgrade head` in the image
CMD) — take a backup before every upgrade (below).
Production hardening before go-live:
1. TLS termination per DEPLOYMENT.md (external proxy or certs in web nginx);
   only web :80/:443 is public — api/db publish no host ports.
2. `SEED_DEMO_USERS` unset; create real admin, disable/rotate any demo users.
3. Restrict Postgres: app role INSERT/SELECT only on `audit_logs`.
4. Firewall: DB port stays unpublished; only proxy ports public.

## Health checks
- `db`: `pg_isready` (compose healthcheck).
- `api`: image + compose healthcheck `GET /api/v1/health` every 30s.
- `web`: `curl -I /` via nginx; `/api/v1/health` through the proxy proves the
  full path: `curl -f http://localhost/api/v1/health`.
- Logs: `docker compose logs -f api` (json-file rotation 10 MB × 3 configured).

## Backup (nightly, off-host copy required)
```bash
# Database (custom format, restorable selectively)
docker compose exec -T db pg_dump -U fpa -d fpa -Fc > backup/fpa-$(date +%F).dump
# Photo/report storage volume
docker run --rm -v digital-fpa-inspection-system_photodata:/data:ro \
  -v "$PWD/backup:/backup" alpine tar czf /backup/photos-$(date +%F).tar.gz -C /data .
sha256sum backup/* >> backup/SHA256SUMS
```
Copy `backup/` off-host (separate disk/object storage). Retention: inspection
records + photos target **7 years** (company/legal confirmation pending per
`retention.years` setting) — keep yearly archival backups immutable for that
period; nightly backups rotate (e.g. 14 daily + 12 monthly + yearly archive).
Never store the only backup on the same host/volume as production.

## Restore (rehearse quarterly on a scratch host)
```bash
docker compose down            # keep volumes; add -v ONLY if wiping scratch env
docker compose up -d db
docker compose exec -T db pg_restore -U fpa -d fpa --clean --if-exists < backup/fpa-YYYY-MM-DD.dump
docker run --rm -v digital-fpa-inspection-system_photodata:/data \
  -v "$PWD/backup:/backup" alpine sh -c "tar xzf /backup/photos-YYYY-MM-DD.tar.gz -C /data"
docker compose up -d
curl -f http://localhost/api/v1/health   # then spot-check login + a photo download
```
Restore DB and photo volume from the **same date** — mismatched pairs orphan
photo rows/files.

## Upgrade & rollback
```bash
# Upgrade
./backup-step-above
git pull && docker compose up -d --build && docker compose ps
# Rollback (code): redeploy previous git tag/commit and rebuild
git checkout <previous-tag> && docker compose up -d --build
# Rollback (schema): alembic downgrade only if the migration is reversible;
# otherwise restore the pre-upgrade pg_dump + photo tarball (data loss = since backup)
docker compose exec api sh -c "PYTHONPATH=. alembic downgrade -1"
```
Tag releases (`git tag vX.Y.Z`) so rollback targets are unambiguous. Never
rollback the DB without also considering photo-storage state.

## CI (`.github/workflows/ci.yml`)
On push (`main`, `feat/**`) and PRs: backend pytest + Alembic-on-SQLite +
pip-audit (non-blocking), web vitest + build + npm audit (non-blocking),
mobile `tsc --noEmit` + jest, and Docker image builds for backend+web.
Audit steps are intentionally non-blocking until the baseline is clean —
review their logs before every release (see SECURITY-AUDIT.md).

## Incident quick reference
| Symptom | First checks |
|---|---|
| API unhealthy | `docker compose logs api`; DB health; JWT_SECRET/POSTGRES_PASSWORD set? |
| 401 for everyone after deploy | JWT_SECRET changed → expected; users re-login |
| Photos 404 after restore | DB/photo backup dates mismatched; volume name correct? |
| Disk full | photo volume + log rotation; `docker system df` |
| Suspected compromise | rotate JWT_SECRET + DB password, revoke refresh tokens (DB), preserve audit_logs + backups for forensics, see SECURITY.md |
