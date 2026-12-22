# Capo production front door: builds the static frontend and bakes it into a
# Caddy image alongside the Caddyfile. Build context is the repository root.
FROM node:22-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# Production build → /app/dist (static assets; no Vite dev server ships).
RUN npm run build

FROM caddy:2-alpine
# Pick up fixed Alpine packages that the upstream tag has not been rebuilt with.
RUN apk upgrade --no-cache
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
# Caddy needs only its two settings. Compose hands every container the whole
# .env.prod, so Caddy starts from an emptied environment holding just those, and
# the database password, SECRET_KEY and SMTP password never reach its process.
CMD ["/bin/sh", "-c", "exec env -i PATH=\"$PATH\" HOME=/root XDG_CONFIG_HOME=/config XDG_DATA_HOME=/data SITE_ADDRESS=\"$SITE_ADDRESS\" CADDY_TLS=\"$CADDY_TLS\" caddy run --config /etc/caddy/Caddyfile --adapter caddyfile"]
