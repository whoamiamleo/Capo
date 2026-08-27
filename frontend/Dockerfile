# Capo frontend image.
FROM node:22-alpine AS base
WORKDIR /app

# Install dependencies first for better layer caching.
COPY package.json package-lock.json ./
RUN npm ci

# Application source.
COPY . .

# Dev server (used by the compose `frontend` service). The Vite proxy forwards
# /api and /ws to the backend so the browser stays same-origin — no backend CORS
# or cookie posture needs loosening. Also the target for `make frontend-check`,
# which overrides the command to run typecheck + lint + tests + audit.
FROM base AS dev
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
