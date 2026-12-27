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
| `web` | `web/Dockerfile` (node build → nginx, non-root) | `127.0.0.1:8080` loopback (TLS override: 80/443) | static; nginx proxies `/api` → `api:8000` |
| `migrate` | `backend/Dockerfile` one-shot | not published | alembic as `fpa_migrator` + grants, then exits |
Mobile (Expo) is distributed separately (EAS/store/internal APK) and talks to
the API over HTTPS via the web origin (`https://<host>/api/v1`); it is not a
Compose service. Full topology/TLS/env guide: [DEPLOYMENT.md](DEPLOYMENT.md).

## Environment variables (names only — never commit values)
| Var | Required | Notes |
|---|---|---|
| `POSTGRES_PASSWORD` | yes (compose fails fast if unset) | bootstrap superuser, init/break-glass only |
| `FPA_MIGRATOR_PASSWORD` / `FPA_APP_PASSWORD` / `FPA_BACKUP_PASSWORD` | yes | least-privilege DB roles (SEC-FPA-007, DEPLOYMENT.md) |
| `JWT_SECRET` | yes (compose fails fast if unset) | ≥32 random chars; rotating it invalidates all access tokens |
| `APP_ENV` | yes, `production` | compose defaults to `production` |
| `CORS_ORIGINS` | prod: set explicitly | comma list; no prod default (unset refuses boot); dev defaults `localhost`+`127.0.0.1` :5173/:8081/:8082 — prefer `127.0.0.1` on Windows (IPv6 `::1` localhost) |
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
cp .env.example .env        # fill all DB role passwords + JWT_SECRET (chmod 600 .env)
docker compose config       # validate YAML + interpolation (fails if secrets unset)
docker compose up -d --build
docker compose ps           # db/api healthy, web up
curl -f http://127.0.0.1:8080/api/v1/health   # via nginx loopback; api has no host port
```
Migrations run automatically on API start (`alembic upgrade head` in the image
CMD) — take a backup before every upgrade (below).
Production hardening before go-live:
1. TLS per DEPLOYMENT.md (external proxy + HSTS, or `docker-compose.tls.yml`);
   base compose is loopback-HTTP only — api/db/migrate publish no host ports.
2. `SEED_DEMO_USERS` unset; bootstrap the real admin (SEC-FPA-011).
3. DB roles verified: `fpa_app` cannot UPDATE/DELETE `audit_logs` (DEPLOYMENT.md query).
4. Encrypted nightly backup scheduled + restore-test passing (below).
5. Firewall: only 443 (+80 redirect) public.

## Health checks
- `db`: `pg_isready` (compose healthcheck).
- `api`: image + compose healthcheck `GET /api/v1/health` every 30s.
- `web`: `curl -I /` via nginx; `/api/v1/health` through the proxy proves the
  full path: `curl -f http://127.0.0.1:8080/api/v1/health`.
- Logs: `docker compose logs -f api` (json-file rotation 10 MB × 3 configured).

## Backup (SEC-FPA-010: encrypted, automated, retention-managed)

`scripts/backup.sh` dumps the DB as the read-only `fpa_backup` role plus
the photo volume, encrypts both (plaintext is refused), writes SHA256SUMS,
and prunes by retention. Pick ONE encryption mode:

```bash
# age (preferred: only the PUBLIC recipient key lives on this host;
# keep the private identity off-host):
BACKUP_ENCRYPTION=age AGE_RECIPIENT=age1... ./scripts/backup.sh
# openssl symmetric (passphrase file chmod 600, outside the repo):
BACKUP_ENCRYPTION=openssl BACKUP_PASSPHRASE_FILE=/etc/fpa-backup.pass ./scripts/backup.sh
./scripts/backup.sh --dry-run     # print plan, dump/delete nothing
./scripts/backup.sh --prune-only  # retention job alone
```

Schedule nightly on the host (cron example in the script header; systemd
timer equivalent is fine) and **copy `backup/` off-host** (separate
disk/object storage) — never keep the only copy on the production host.
Retention (script-enforced): daily 35 days, 1st-of-month 400 days,
1-January kept forever. Inspection records/photos target **7 years**
(company/legal confirmation pending): move yearly archives to immutable
off-host storage for that period. Env knobs: `BACKUP_DIR`,
`BACKUP_RETENTION_DAYS`, `BACKUP_MONTHLY_DAYS`, `PHOTODATA_VOLUME`.

## Restore (verify often; rehearse quarterly on a scratch host)

Verify any backup without touching production (checksum + decrypt +
`pg_restore --list` TOC check):

```bash
BACKUP_ENCRYPTION=age AGE_IDENTITY_FILE=/path/to/offhost-key.txt \
  ./scripts/restore-test.sh backup/fpa-YYYY-MM-DD.dump.age
```

Full rehearsal / real restore (scratch host first; DB + photos from the
**same date** or photo rows/files orphan):

```bash
age -d -i /path/to/offhost-key.txt backup/fpa-YYYY-MM-DD.dump.age > /tmp/fpa.dump
# (openssl mode: openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
#    -pass file:/etc/fpa-backup.pass -in backup/fpa-YYYY-MM-DD.dump.enc > /tmp/fpa.dump)
docker compose up -d db
docker compose exec db sh /docker-entrypoint-initdb.d/01-roles.sh   # roles on fresh volume
docker compose exec -T db pg_restore -U fpa -d fpa --clean --if-exists < /tmp/fpa.dump
docker compose exec db sh /docker-entrypoint-initdb.d/01-roles.sh   # re-own objects to fpa_migrator
# photos: decrypt tarball, extract into the photodata volume, then:
docker compose up -d --build        # migrate re-applies grants
curl -f http://127.0.0.1:8080/api/v1/health   # then spot-check login + a photo
shred -u /tmp/fpa.dump              # decrypted dump must not linger
```

Record each rehearsal date/result; a backup that has never been restored
is not a backup.

## Upgrade & rollback
```bash
# Upgrade
./backup-step-above
git pull && docker compose up -d --build && docker compose ps
# Rollback (code): redeploy previous git tag/commit and rebuild
git checkout <previous-tag> && docker compose up -d --build
# Rollback (schema): alembic downgrade only if the migration is reversible;
# otherwise restore the pre-upgrade pg_dump + photo tarball (data loss = since backup)
docker compose run --rm migrate sh -c "PYTHONPATH=. alembic downgrade -1 && python /scripts/apply_db_grants.py"
```
Tag releases (`git tag vX.Y.Z`) so rollback targets are unambiguous. Never
rollback the DB without also considering photo-storage state.

## CI (`.github/workflows/ci.yml`)
On push (`main`, `feat/**`) and PRs: backend pytest + Alembic-on-SQLite +
pip-audit, web vitest + build + npm audit, mobile `tsc --noEmit` + jest,
Docker builds + non-root/loopback-port gates + Trivy, and a `security`
job (gitleaks, bandit, script dry-runs). Audit/SAST steps are
non-blocking until their baseline is triaged — review logs before every
release, then make them gating (SEC-FPA-034, DEPLOYMENT.md). Dependabot
proposes weekly pip/npm/docker/actions updates as PRs. Note: pushing
`.github/workflows/*` changes requires a token with `workflow` scope.

## Incident quick reference
| Symptom | First checks |
|---|---|
| API unhealthy | `docker compose logs api`; DB health; JWT_SECRET/POSTGRES_PASSWORD set? |
| 401 for everyone after deploy | JWT_SECRET changed → expected; users re-login |
| Photos 404 after restore | DB/photo backup dates mismatched; volume name correct? |
| Disk full | photo volume + log rotation; `docker system df` |
| Suspected compromise | rotate JWT_SECRET + DB password, revoke refresh tokens (DB), preserve audit_logs + backups for forensics, see SECURITY.md |
