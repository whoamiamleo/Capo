# Contributing to Capo

Thanks for taking the time. Capo is an open-source, self-hosted pentesting methodology
coverage tool by MAFIAsec, and outside contributions are welcome.

This guide covers getting a local instance running, the checks to run before you open a
pull request, and the conventions the codebase already follows.

## Security issues are different

**Do not open a public issue for a security vulnerability.** Report it privately to
**leo@mafiasec.ca**. See **[SECURITY.md](SECURITY.md)** for what to include and what
happens next.

Everything else belongs in a normal GitHub issue.

## Bugs and feature requests

Open an issue on the [GitHub repository](https://github.com/whoamiamleo/Capo).

For a bug, please include the version or commit you are on, what you expected, what
actually happened, and the steps to reproduce it. Check
**[TROUBLESHOOTING.md](TROUBLESHOOTING.md)** first, since the common setup snags are
already documented there.

For a feature, describe the problem you are trying to solve before the solution you have
in mind. Capo is deliberately small, so a change that fits an existing concept lands more
easily than one that adds a new one.

## Development setup

You need Docker and Docker Compose v2. No local Python or Node install is required,
because everything runs in containers.

```bash
git clone https://github.com/whoamiamleo/Capo.git capo
cd capo
docker compose up --build                                  # db + api + Vite dev server
make seed                                                  # load OWASP WSTG, idempotent
make create-root EMAIL=you@example.com COMPANY='Acme Inc'  # bootstrap the root account
```

Open `http://localhost:5173` and sign in as root. Use `localhost` rather than
`127.0.0.1` or a LAN IP, so the browser honours the Secure session cookie. The API is on
`http://localhost:8000`, with interactive docs at `/docs` and probes at `/healthz` and
`/readyz`.

`make up` starts the stack detached and rebuilds it, and `make down` stops it.

This is the development stack, with a Vite dev server and hot reload. Do not expose it.
Production is a separate fail-closed stack described in **[DEPLOY.md](DEPLOY.md)**.

New to the app itself? **[TESTER-QUICKSTART.md](TESTER-QUICKSTART.md)** walks through the
tester flow, from sign-in to a working coverage board.

### Iterating on the frontend

`./frontend` is bind-mounted into the container, so edits apply immediately with hot
reload. Nothing to rebuild.

### Iterating on the backend

The `api` and `test` services run from the **baked image** with no bind mount, so a
backend edit does not reach a running container until you rebuild. This catches people
out, so it is worth stating plainly:

- `make up` rebuilds and restarts the stack, which is how a backend edit reaches the
  running app.
- `make backend-check` rebuilds the test image first (via `make build-test`) and then
  runs the suite, so it always tests your current source.
- A bare `docker compose run test` does **not** rebuild, so it can quietly run stale
  code and report a pass that means nothing.

## Checks

Run the full battery before opening a pull request. It runs in Docker, so it needs no
local toolchain.

```bash
make check            # everything below
make backend-check    # rebuild test image, then ruff + bandit + pip-audit + pytest
make frontend-check   # tsc typecheck + eslint + vitest + npm audit
```

Narrower targets are available while you work. `make lint` runs ruff, `make test` runs
pytest, `make security-static` runs bandit plus pip-audit, and `make build-test` rebuilds
the test image on its own.

CI runs the same `make check` on every pull request and on every push to `main`, so a
pull request has to be green before it can be merged. The workflow shells out to the
Makefile target rather than restating the tools, which means what runs in CI is exactly
what runs on your machine.

Run it locally before you push anyway. It is the same battery, and finding a failure
locally is faster than waiting on a runner.

## Code standards

These are already enforced across the codebase, so matching them keeps a review short.

### Punctuation in prose

No em dashes, no semicolons, and no sentence-colons. Write plain sentences instead.
Hyphens in compound words are fine, and so is a colon introducing a list or a code block.
This applies to documentation, comments, docstrings, and commit messages.

### No real third-party domains

Test fixtures, examples, and sample values use reserved domains only, such as
`example.com`, `example.org`, `example.net`, or a name under `.example`, `.test`, or
`.internal`. Do not use a real company's domain as fake data. Genuine links to real
services in documentation, such as the Docker install guides, are fine.

### Tests for new behaviour

New behaviour needs a test. A change to a security property needs a test that asserts
that property, since the suite already covers fail-closed unauthenticated access,
cross-engagement access returning 404, JWT handling, cookie attributes, and rate
limiting.

### Schema changes need a migration

Schema changes go through Alembic. Generate and apply one with:

```bash
cd backend
alembic revision --autogenerate -m "describe change"
alembic upgrade head
```

The test suite builds its schema by **running the migrations**, not from the model
metadata, so a model change without a matching migration fails the suite. That is
deliberate, and it means the migration is exercised on every run.

### Methodologies are data

A new methodology is a JSON file, not code. The format is documented in
**[docs/methodology-format.md](docs/methodology-format.md)**, and existing files live in
**[`methodologies/`](methodologies/)**.

## Pull requests

- Work on a branch, or on a fork if you do not have push access.
- Keep a pull request focused on one concern. Several small ones review faster than one
  large one.
- Describe what changed, why, and how you verified it. If it changes behaviour a user can
  see, say so plainly.
- Make sure `make check` is green locally, and green in CI once the pull request is open.
- Update the documentation in the same pull request when behaviour changes.

## License

Capo is MIT licensed, see [LICENSE](LICENSE). Contributions are accepted under the same
license.
