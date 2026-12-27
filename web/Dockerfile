# Web portal: Vite build -> nginx static + /api reverse proxy to backend.
# FPA-QA-012/SEC-FPA-034: exact version tags. Digest pinning procedure:
# docs/DEPLOYMENT.md (resolve + record digests on a networked machine,
# then FROM image@sha256:...). Bump deliberately, with lockfile review.
FROM node:22.14.0-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
# Fail loudly on lockfile drift: never fall back to npm install,
# which silently resolves different versions than tested.
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27.3-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
# SEC-FPA-034: run nginx as the unprivileged `nginx` user on high ports
# (8080 HTTP / 8443 HTTPS in nginx-tls.conf); compose maps 80/443 or the
# loopback bind onto them. Pid + temp paths must be writable by nginx.
RUN mkdir -p /var/cache/nginx /tmp/nginx \
    && chown -R nginx:nginx /var/cache/nginx /usr/share/nginx/html /tmp/nginx
USER nginx
EXPOSE 8080 8443
HEALTHCHECK --interval=30s --timeout=5s CMD wget -qO- http://127.0.0.1:8080/ >/dev/null || exit 1
CMD ["nginx", "-g", "pid /tmp/nginx.pid; daemon off;"]
