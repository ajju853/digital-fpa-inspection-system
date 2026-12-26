# Deployment — Digital FPA Inspection System

Production deployment guide: network topology, required environment, TLS
termination, and the local-debugging override. Backup/restore, upgrade and
rollback procedures live in [DEVOPS.md](DEVOPS.md). No production deploy has
been performed from this repo yet.

## Network topology (only `web` is public)

```
                        host
  browser / mobile ──►  web (nginx) :80 published  ──► static SPA
                              │  /api/ reverse proxy (web/nginx.conf)
                              ▼
                        api (uvicorn) :8000  expose only, NOT published
                              │
                              ▼
                        db (postgres) :5432  NOT published
```

| Service | Host port | Reachable from |
|---|---|---|
| `web` | `80:80` published | anyone who can reach the host |
| `api` | none (`expose: 8000`) | Compose network only, as `api:8000` |
| `db` | none | Compose network only, as `db:5432` |

Rules that keep this true:

- `docker-compose.yml` must never gain a `ports:` mapping for `api` or `db`.
  The API is reached exclusively through the nginx `/api/` reverse proxy, so
  every request passes the nginx security headers and the 12 MB body-size cap,
  and TLS (below) terminates in exactly one place.
- The mobile app must call the **web origin**, e.g.
  `EXPO_PUBLIC_API_URL=https://fpa.example.com/api/v1` — there is no public
  `:8000` to point at, by design.
- To serve the portal on a different host port, change only the left side of
  the `web` mapping (e.g. `"8080:80"`) and set `CORS_ORIGINS` to the matching
  public origin.
- Firewall: allow inbound 80 (and 443 with TLS) only. 8000/5432 should have
  nothing listening on the host at all — verify after deploy with
  `ss -tlnp` (or `netstat -tlnp`): only `:80` (and `:443`) from this stack.

## Required environment variables

Copy `.env.example` to `.env`, `chmod 600 .env`, and replace every
`change-me` value. Compose fails fast if the required secrets are unset.

| Var | Required | Notes |
|---|---|---|
| `POSTGRES_PASSWORD` | yes | Strong random password for the `fpa` DB role. Also interpolated into the API's `DATABASE_URL` by Compose. |
| `JWT_SECRET` | yes | ≥32 random characters (e.g. `openssl rand -hex 32`). Rotating it invalidates all access tokens; users must log in again. |
| `APP_ENV` | yes, `production` | Passed to the API container; Compose defaults it to `production` if unset. Set it explicitly so the deployment intent is unambiguous. |
| `CORS_ORIGINS` | yes in prod | Comma-separated public origin(s) of the portal, exactly as users reach it, e.g. `https://fpa.example.com`. Default `http://localhost` is for local runs only. Same-origin browser traffic through nginx does not need CORS, but the API still enforces this allow-list for cross-origin callers. |
| `SEED_DEMO_USERS` | **must be unset/0** | `1` creates demo accounts. Never set in production; create the real admin and disable/rotate any demo users. |

Generate secrets with `openssl rand -hex 32`. Never commit `.env` (it is
gitignored) and never reuse the example values.

## Deploy

```bash
git clone <repo> && cd digital-fpa-inspection-system
cp .env.example .env        # fill POSTGRES_PASSWORD + JWT_SECRET, chmod 600 .env
docker compose config       # validate YAML + interpolation (fails if secrets unset)
docker compose up -d --build
docker compose ps           # db/api healthy, web up
curl -f http://localhost/api/v1/health   # full path: nginx -> api
curl -I http://localhost/                # SPA shell
```

Migrations run automatically on API start (`alembic upgrade head` in the
image CMD) — take a backup before every upgrade (see DEVOPS.md). The backend
image installs the pinned `backend/requirements.runtime.lock.txt` (exact
versions, runtime deps only — no pytest/httpx), so the deployed dependency
set is exactly the tested one.

## TLS termination

Plain HTTP on port 80 is acceptable only on a trusted, isolated network.
For anything else terminate TLS in one of these two ways:

### Option A — external reverse proxy (recommended)

Put Caddy / nginx / Traefik on the host (or a load balancer) in front of the
stack, terminating HTTPS and proxying to the `web` service. Keep the stack
itself bound to loopback so the proxy is the only way in: change the `web`
mapping to `"127.0.0.1:80:80"`. Example Caddyfile (automatic Let's Encrypt):

```
fpa.example.com {
    reverse_proxy 127.0.0.1:80
}
```

Then set `CORS_ORIGINS=https://fpa.example.com` and point the mobile app at
`https://fpa.example.com/api/v1`.

### Option B — certificates mounted into the web nginx

Mount your certificate/key into the `web` container and add a 443 server
block. Create `web/nginx-tls.conf` (mirrors `web/nginx.conf`, plus TLS,
HSTS, and an HTTP→HTTPS redirect):

```nginx
server {
    listen 80;
    server_name _;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name _;
    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;

    root /usr/share/nginx/html;
    index index.html;

    add_header X-Content-Type-Options nosniff always;
    add_header X-Frame-Options DENY always;
    add_header Referrer-Policy no-referrer always;
    add_header Permissions-Policy "camera=(), microphone=(), geolocation=()" always;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;

    location /api/ {
        proxy_pass http://api:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        client_max_body_size 12m;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }

    location /assets/ {
        expires 1y;
        add_header Cache-Control "public, immutable";
    }
    location = /index.html {
        add_header Cache-Control "no-store";
    }
}
```

And a `docker-compose.tls.yml` next to `docker-compose.yml` that mounts the
certs + TLS config and publishes 443 (keep the key file `chmod 600`, owned by
root, outside the repo — e.g. `/etc/fpa-certs/`):

```yaml
services:
  web:
    ports:
      - "443:443"
    volumes:
      - /etc/fpa-certs/fullchain.pem:/etc/nginx/certs/fullchain.pem:ro
      - /etc/fpa-certs/privkey.pem:/etc/nginx/certs/privkey.pem:ro
      - ./web/nginx-tls.conf:/etc/nginx/conf.d/default.conf:ro
```

Deploy with both files:
`docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build`
and set `CORS_ORIGINS=https://<your-host>`. Renewing the certificate means
replacing the mounted files and `docker compose ... restart web`.

## Local debugging override (loopback API access)

For debugging on your own machine only, `docker-compose.local.yml` binds the
API to host loopback so you can reach `http://127.0.0.1:8000/api/v1/health`
or `/docs` directly:

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d
```

The file is deliberately **not** named `docker-compose.override.yml`, so
Compose never auto-loads it — you must opt in with `-f` every time. The bind
is `127.0.0.1:8000:8000` (loopback only, unreachable from other machines).
Never copy this file to a production/shared host and never change the bind to
`0.0.0.0` — that re-exposes the API publicly, bypassing nginx.
