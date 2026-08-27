# Capo frontend

React, Vite, and TypeScript client for Capo. Tight dependency footprint:
`react-router-dom`, `@tanstack/react-query`, native `WebSocket`, plain CSS.

## Develop

In Docker (recommended, same as the deploy story):

```bash
docker compose up           # from the repo root: db + api + frontend
```

On the host:

```bash
npm install
npm run dev                 # proxies /api and /ws to http://localhost:8000
```

## Checks

```bash
npm run typecheck   # tsc --noEmit
npm run lint        # eslint
npm test            # vitest (component + integration)
npm run build       # production bundle
```

Or `make frontend-check` from the repo root, which runs all of the above plus
`npm audit` in Docker.

## Security posture

- **Same-origin via the Vite proxy.** The browser only talks to the dev-server origin,
  and `/api` and `/ws` are proxied to the backend, so the SameSite cookie, CORS, and
  Origin (CSWSH) checks are never loosened.
- **No tokens in JavaScript.** The JWT is in an httpOnly cookie set by the backend. The
  client never reads or stores it (nothing in `localStorage`), and all requests use
  `credentials: 'include'`.
- **No unsanitized HTML.** User-supplied content (notes, names) is rendered as text,
  with no `dangerouslySetInnerHTML`. A `reference_url` is rendered as a link only when
  it is a safe `http(s)` URL. Both are covered by regression tests.

## Structure

```
src/
  api/         client (fetch + credentials), typed endpoints, API types
  hooks/       auth, data queries and mutations, useCoverageSocket (live updates)
  components/  layout, coverage row, summary panel, chain panel, ui bits
  pages/       login, register, engagement list, coverage board
  lib/         query client and keys, status labels, url and theme helpers
  test/        vitest setup, fetch mock, render helpers and fixtures
```
