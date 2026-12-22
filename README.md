![Capo](docs/logo.jpg)

# Capo

> Every crew needs a Capo.

Capo is an open-source, self-hosted **pentesting methodology coverage tool** by MAFIAsec.
A crew bootstraps an engagement against a methodology, divides the work on a shared
board, and watches coverage update in real time as findings open up new tests.

![Capo demo showing engagements, the coverage board, chain suggestions, live updates and admin screens](docs/demo.gif)

## Why

On a multi-tester engagement the methodology usually lives in a spreadsheet that nobody
owns. Two people test the same thing, a whole category is never touched, and the fact
that one confirmed finding unlocks four other tests exists only in someone's head.

Capo makes that state shared and live. Every test case is one card with one state. The
board updates for the whole crew the moment anyone touches it, and a confirmed finding
tells you, with a written reason, what to try next.

**Who it is for.** Pentest teams, red teams, and consultancies that run repeatable
methodologies and want coverage they can see. It is self-hosted, so engagement data stays
on infrastructure you control.

## Features

- **Real-time multiplayer board.** One card per test case, grouped by category. Claim,
  status, priority, and notes. Every change broadcasts over a WebSocket to every member
  of the engagement, so nobody works from a stale view or duplicates a teammate's test.
- **Chain suggestions with rationales.** Marking a card **Pwned** surfaces the test cases
  that finding can lead to, each with an authored one-line reason for that specific hop
  and a jump straight to the target's card.
- **Methodology-agnostic.** OWASP WSTG v4.2 ships built in (97 test cases, 12 categories,
  45 chain edges). Methodologies are plain JSON data, so you can author and import your
  own without touching code.
- **Roles and per-engagement membership.** Four global roles plus an explicit
  per-engagement manager right, enforced server-side. Non-members get a 404, so
  engagement existence is never leaked.
- **Self-hosted with auto-TLS.** A fail-closed production stack behind Caddy that refuses
  to start on insecure config and never serves plain HTTP. One interactive command stands
  it up on any Linux host with Docker.
- **Account management with or without email.** Email verification and password reset over
  SMTP, plus a host-only CLI that mints the same real tokens and prints the link, so an
  instance with no mail server is still fully operable.
- **Audit log and notes policy.** Root sees a log of security-relevant events. A
  root-configurable one-time acknowledgment reminds testers never to paste sensitive data
  into notes.

## Quick start

### Deploy an instance

On a Linux host with Docker and ports 80 and 443 reachable:

```sh
git clone https://github.com/whoamiamleo/Capo.git capo
cd capo
make deploy
```

`make deploy` is interactive. It generates strong secrets, enforces TLS (Let's Encrypt
for a real domain, self-signed for an internal host), keeps registration
allowlist-restricted, and bootstraps the single root account. The methodology catalogue
is seeded automatically on first boot, so the board is ready to bootstrap coverage.

Full walkthrough, every prompt, reconfigure, account management, and backups are in
**[DEPLOY.md](DEPLOY.md)**. Fly.io is documented there as a lower-setup alternative.

### Run it locally

```bash
docker compose up --build   # db + api + Vite dev server
make seed                   # load OWASP WSTG (idempotent)
```

Open `http://localhost:5173`. Use `localhost` rather than a LAN IP or `127.0.0.1`, so the
Secure session cookie is honoured. The API is on `http://localhost:8000` with interactive
docs at `/docs` and probes at `/healthz` and `/readyz`.

Create the root account, then sign in with it:

```bash
make create-root EMAIL=you@example.com COMPANY='Acme Inc'
```

This is the **development** stack with hot reload. Do not expose it. Use the production
stack above for anything real.

New to the app itself? The **[tester quickstart](TESTER-QUICKSTART.md)** goes from sign-in
to a working board in about ten minutes.

## Core concepts

**Engagement.** One assessment, with a client name, a type (web app, API, internal
network, red team, and others), a lifecycle status, and a member list. Leads, admins, and
root create engagements. The creator is its first manager.

**Coverage board.** Bootstrapping an engagement against a methodology creates one
**coverage item** per test case. Each item carries a status (not started, in progress,
completed, blocked, N/A), an assignee, a priority, and notes. Completion is the share of
*applicable* items marked completed, so marking something N/A shrinks the denominator
instead of quietly counting against you.

**Claim and Pwned.** **Claim** assigns an item to you and tells the crew you have it,
which is how work gets divided without collisions. **Pwned** is a separate flag meaning
"confirmed and chainable", independent of status. Only Pwned drives chain suggestions.

**Chains.** A test case can declare directed edges to other test cases, each carrying its
own required rationale. Marking a source Pwned lists those targets on its card as chain
suggestions. Following one jumps to the target's existing card, to any depth. Nothing is
created and no card is duplicated, so a test case reached from three different sources is
still one card with one state.

**Roles.** Four global roles, most to least privileged: **root**, **admin**, **lead**,
**consultant**. Registration always creates a consultant. Roles are never client-settable
and are enforced server-side at a single chokepoint. Managing an engagement's members is a
separate, explicit right (`is_manager`) that membership alone never implies.

Root is the single permanent top authority and the only role that can assign or revoke
admin. It exists only through the host CLI, off the network, and exactly one exists for
the life of the instance. **[SECURITY.md](SECURITY.md)** has the full rule set.

## Methodologies

Methodologies are versioned **data**, not code. **[`methodologies/`](methodologies/)**
holds ready-to-import files, currently the full OWASP WSTG v4.2 set. The seeder reads that
folder in place, so the file you download is exactly what the instance ships.

Import one by signing in as root and using **Settings**, then **Import methodology**. Or
from the CLI:

```bash
make seed      # loads or updates every file in methodologies/, idempotent
```

**Write your own.** The JSON format is documented in
**[docs/methodology-format.md](docs/methodology-format.md)**, with every field, the
validation rules, and a complete example. Both import paths run the same validation and
the same idempotent upsert keyed by `(name, version)`. Bumping the version creates a
separate methodology and leaves in-flight engagements untouched, and a methodology any
engagement is using cannot be deleted.

## Documentation

| Document | What it covers |
| --- | --- |
| [DEPLOY.md](DEPLOY.md) | Production deploy, prompts, reconfigure, account management, backups |
| [TESTER-QUICKSTART.md](TESTER-QUICKSTART.md) | First ten minutes in the app, sign-in to a live board |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Common setup snags and their fixes |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Dev setup, the checks to run, code standards, pull requests |
| [SECURITY.md](SECURITY.md) | Auth, sessions, authorization model, hardening checklist, accepted risks |
| [docs/methodology-format.md](docs/methodology-format.md) | The methodology JSON spec |
| [methodologies/](methodologies/) | Importable methodology files |

## Stack

| Layer      | Technology                              |
| ---------- | --------------------------------------- |
| Backend    | Python 3.12, FastAPI                    |
| Database   | PostgreSQL 16                           |
| ORM        | SQLAlchemy 2.0 (async, asyncpg)         |
| Migrations | Alembic                                 |
| Real-time  | WebSockets (wsproto)                    |
| Frontend   | React, Vite, TypeScript, TanStack Query |
| Front door | Caddy (auto-HTTPS)                      |
| Container  | Docker, Docker Compose                  |

## Development

The full check battery runs in Docker, with no local Python needed:

```bash
make check            # backend and frontend
make backend-check    # ruff + bandit + pip-audit + pytest
make frontend-check   # tsc + eslint + vitest + npm audit
```

The suite covers functional behaviour (auth, engagements, membership, methodology import,
coverage lifecycle, WebSocket broadcast) and security properties (fail-closed
unauthenticated access, cross-engagement IDOR returning 404, JWT tampering, expiry and
`alg=none`, cookie attributes, rate limiting, SQL-injection inertness).

To run the backend without Docker, point at a local Postgres:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd backend
export POSTGRES_HOST=localhost
alembic upgrade head
uvicorn main:app --reload --ws wsproto
```

New migrations:

```bash
cd backend
alembic revision --autogenerate -m "describe change"
alembic upgrade head
```

The local `backend/websockets/` package shadows the PyPI `websockets` library on
`sys.path`, so the server is always run with `--ws wsproto`.

## Contributing

Contributions are welcome. **[CONTRIBUTING.md](CONTRIBUTING.md)** covers the development
setup, the checks to run before a pull request, and the code standards the project
follows.

Found a security vulnerability? Do not open a public issue. Report it privately to
leo@mafiasec.ca, as described in **[SECURITY.md](SECURITY.md)**.

## License

MIT, see [LICENSE](LICENSE).
