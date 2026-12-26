# Web portal: Vite build -> nginx static + /api reverse proxy to backend.
# FPA-QA-012: exact version tags (digests unavailable offline; see
# docs/DEPENDENCY-AUDIT.md for the digest-pinning procedure).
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
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s CMD wget -qO- http://localhost/ >/dev/null || exit 1
