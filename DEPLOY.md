# Deploying Capo in production

Capo ships a **secure-by-default** production stack (`docker-compose.prod.yml`),
separate from the dev stack. It is **fail-closed**. It refuses to start on insecure or
incomplete configuration and tells you exactly what to fix. There is no plain-HTTP mode,
no dev server, and no weak default secret.

The production front door is **Caddy**. It terminates TLS (a free Let's Encrypt
certificate for a real domain, or a self-signed one otherwise), serves the built
frontend, and reverse-proxies `/api` and `/ws` to the backend on the same origin. HTTP
on port 80 is always redirected to HTTPS.

Two ways to deploy:

- **[Self-host quickstart](#self-host-quickstart-recommended)**, one interactive command
  on any Linux host you control. The recommended path.
- **[Fly.io](#flyio-a-lower-setup-alternative)**, a lower-setup managed alternative.

Both produce the same fail-closed, always-TLS, allowlist-restricted instance.

## Self-host quickstart (recommended)

`make deploy` runs an interactive script (`deploy/self-host.sh`) that stands up a secure
instance by construction. It generates strong secrets (you never see or set them),
always uses TLS, keeps registration allowlist-restricted, and lets the fail-closed
preflight validate everything before serving. It never offers an insecure shortcut.

### Prerequisites

- **A Linux VM or VPS you control.** Any provider works. You need shell access and ports
  **80** and **443** reachable.
- **Docker and Docker Compose v2.** Install with Docker's official guides,
  [Docker Engine](https://docs.docker.com/engine/install/) and
  [Docker Compose](https://docs.docker.com/compose/install/). The deploy script checks
  for both and stops with a pointer if they are missing. It will not install system
  packages for you.
- **DNS**, only for a trusted certificate. An A or AAAA record for your domain (for
  example `capo.example.com`) pointing at the host's public IP. Not needed for a
  self-signed or internal deploy.

### Deploy

```sh
git clone https://github.com/whoamiamleo/Capo.git capo
cd capo
make deploy
```

Answer the prompts (walked through [below](#the-interactive-prompts)). On success the
script prints your URL, the TLS mode, whether SMTP and registration are configured, and
next steps. It writes strong random secrets to `.env.prod` (mode `600`, gitignored,
never committed). You never handle a secret, and there is no way to end up on plain HTTP
or with a weak key.

## The interactive prompts

Each prompt below matches the script exactly.

### 1. TLS (two equal choices, both are TLS)

There is no plain-HTTP option. Pick the one that matches your setup.

1. **Public domain, automatic trusted certificate (Let's Encrypt).** Requires a DNS
   record pointing at the host. You enter the domain (for example `capo.example.com`)
   and a contact email for ACME renewal notices (for example `admin@example.com`).
   Browsers show a normal padlock.
2. **No domain, internal, or sandboxed, self-signed certificate.** A first-class choice
   for labs, air-gapped hosts, and internal networks. You enter the exact host or IP you
   browse to (for example `capo.internal` or `203.0.113.10`). Traffic is fully
   encrypted. Browsers show a one-time trust warning you accept once, and there is no
   public-CA identity.

Either way the browser-facing HTTPS origin is wired into the WebSocket origin check and
CORS automatically.

### 2. SMTP (configure now, or skip)

Verification email is what lets people self-register and confirm their address.

1. **Configure SMTP now.** Enter host, port, username, password, from-address, and
   transport (starttls, ssl, or none). Credentials come from any SMTP provider, such as
   Amazon SES, Postmark, SendGrid, Mailgun, Gmail/Workspace, or a self-hosted relay. They
   are read from the environment, never stored in the database, never logged. With
   starttls and ssl, Capo checks the mail server's certificate and hostname, so the
   relay needs a certificate your system trusts.
2. **Skip for now, root-only instance.** Only the root account exists, and no one else
   can self-register until you add SMTP later (see [Reconfigure](#reconfigure-later)).

Without a way to send verification mail, self-registration cannot complete, so skipping
SMTP deliberately keeps the instance root-only.

### 3. Registration allowlist (always restricted)

Registration is always restricted to an allowlist. There is no open mode. An email may
register only if its **domain** is allowed OR its exact **address** is allowed.

- **Allowed email domains** (comma-separated, or blank), for example
  `example.com,contractor.example.net`.
- **Allowed individual emails** (comma-separated, or blank), to permit a specific person
  without allowing their whole domain.
- **Blank both** means registration is closed (only root). You can open it anytime in the
  app (root, then Settings).

If you skipped SMTP, the instance is root-only regardless of the allowlist until SMTP is
configured, so the script leaves the domain allowlist empty in that case (an allowlist
with no way to send verification mail would fail the fail-closed preflight). Configure
SMTP first, then set the allowlist.

> Individual email addresses are managed **in the app** (root, then Settings), not in
> `.env.prod`. The script surfaces what you entered and points you there. See
> [After deploying](#after-deploying).

### 4. Root admin email

The login for the single **root** account the script bootstraps (via `create-root`). You
set the root password on the terminal and enter a company name. Root is created verified
and immediately usable, with no email round-trip.

## Reconfigure later

Deploy-level settings change over time. Re-run the script (it detects the existing
`.env.prod` and enters reconfigure), or run it directly:

```sh
make reconfigure
```

It can update **SMTP** and **TLS**, then rebuild and restart the stack. It never
regenerates your secrets (`SECRET_KEY`, `POSTGRES_PASSWORD`), because regenerating them
would sign out every session and lock the app out of its database.

**The common case, "I skipped SMTP, now I want registration":**

```sh
make reconfigure
# choose: 1) Update SMTP, then enter your provider's host/port/user/password/from/TLS
```

After SMTP is in place, open root then Settings in the app and add the allowed domains
and individual addresses. Registration is now live for those users.

**What the script manages vs what is in-app:**

| Managed by the script (deploy-level, in `.env.prod`) | Managed in the app (root, then Settings) |
| --- | --- |
| Secrets (`SECRET_KEY`, `POSTGRES_PASSWORD`), generated once, preserved | Registration allowlist (domains and individual emails) |
| TLS (`SITE_ADDRESS`, `CADDY_TLS`), the public origin, and the emailed-link base (`FRONTEND_BASE_URL`) | Notes policy (enforcement toggle) |
| SMTP settings | Company name |

Reconfigure deliberately does not touch the in-app allowlist. That lives in the running
app so you can adjust it without a redeploy. One exception applies to the boot-time
domain allowlist in `.env.prod` (`REGISTRATION_ALLOWED_DOMAINS`). If you switch SMTP
off, the script clears that variable and tells you which domains it removed, because
registration without email verification fails the startup check.

## After deploying

1. **Log in as root** at your URL with the email and password you set during
   `create-root`. On a self-signed deploy, accept the one-time browser trust warning.
2. **Configure the registration allowlist** in **Settings**. Add allowed email domains
   and any allowed individual addresses. Individual-email entries are in-app only, so
   this is where they are set.
3. **Onboard users.** They self-register against the allowlist and verify by email
   (requires SMTP). Root assigns admins, and admins or root assign lead and consultant.
   Without SMTP, Settings refuses to add allowlist entries and registration stays
   closed, because new accounts could never be activated. "Forgot password?" sends
   nothing either, and no link is ever written to the logs. You can provision and
   recover accounts entirely from the host instead. See
   [Account management](#account-management-no-smtp-required).
4. **Set up backups.** See [Backups](#backups). They are your responsibility. Prioritize
   the forensic acknowledgment and audit tables.

> **Methodology data is seeded for you.** The production entrypoint loads the OWASP WSTG
> v4.2 catalogue on every start, idempotently, so restarts never duplicate it. A fresh
> install therefore has a populated methodology dropdown and can bootstrap coverage with
> no manual step. If the dropdown is ever empty, see
> [Troubleshooting](TROUBLESHOOTING.md#the-methodology-dropdown-is-empty).

Hitting a snag? See **[TROUBLESHOOTING.md](TROUBLESHOOTING.md)** for common setup issues
and fixes.

## Account management (no SMTP required)

Capo can email verification and password-reset links, but it does not depend on it.
Every account operation is available from the host shell, so an instance with no mail
server is still fully operable and a user who cannot receive mail is still recoverable.

These are **host-only**. There is no API for them, for root or anyone else. The
authorization boundary is shell access to the box, the same as `create-root`.

```sh
# Substitute your compose file. On a dev box it is just `docker compose`.
alias capo="docker compose -f docker-compose.prod.yml exec api python -m manage"

capo create-user alice@example.com          # new account, ready to sign in
capo set-password alice@example.com         # set a password directly
capo reset-link alice@example.com           # print a reset link to hand over
capo verify-link alice@example.com          # print a verification link to hand over
```

| Command | What it does |
| --- | --- |
| `create-user <email>` | Creates a **consultant**, already verified, with the password you set. It can sign in immediately, no email round-trip. Prompts for the password, or take `--password` (see the warning below) and `--name`. Refuses a duplicate email. Root is vouching for the account, so the registration allowlist does not apply. |
| `set-password <email>` | Sets an existing user's password. **Signs out all of their sessions**, exactly as a completed reset does. Prompts, or `--password`. |
| `reset-link <email>` | Mints a real password-reset token and prints its link for you to hand over out of band. Expires in **1 hour**, single use. |
| `verify-link <email>` | Mints a real verification token and prints its link. Expires in **24 hours**, single use. |

The links are the same tokens the email flows issue, high-entropy, stored only as a
hash, single-use, expiring. Only the delivery changes, since you carry the link instead
of a mail server. Issuing one replaces any previous link for that user.

> **`--password` puts a secret in your shell history** and in `ps` for every user on the
> box. It exists for scripted provisioning. Prefer the prompt when a human is at the
> keyboard.

Roles are unchanged by any of this. `create-user` mints consultants only, exactly like
self-service registration. `create-root` remains the single path to root, and elevation
stays an in-app, admin-only action.

## Manual configuration (advanced)

If you would rather write `.env.prod` yourself instead of using the script, the same
fail-closed stack is available directly:

```sh
make generate-secrets                          # strong random SECRET_KEY + DB password into .env.prod (never overwrites)
$EDITOR .env.prod                              # set the deployer choices below
make prod-create-root EMAIL=admin@example.com  # bootstrap root (prompts for password + company)
make prod-up                                   # build and launch (refuses to boot if misconfigured)
```

`make generate-secrets` fills `SECRET_KEY` and `POSTGRES_PASSWORD` with strong random
values (mode `600`). You set the rest.

**TLS (required)**, pick one:

```
# A domain (trusted, auto-renewing Let's Encrypt cert):
SITE_ADDRESS=capo.example.com
CADDY_TLS=admin@example.com          # your email, for ACME renewal notices

# No domain / internal host (self-signed cert):
SITE_ADDRESS=capo.internal           # the exact hostname or IP you browse to
CADDY_TLS=internal                   # Caddy's internal CA (browsers show a warning)
```

**Public origin (required)**, your browser-facing HTTPS URL. `BACKEND_CORS_ORIGINS`
backs the WebSocket origin check, and `FRONTEND_BASE_URL` is the base for emailed
verification and password-reset links (web and CLI). Set both to your public HTTPS
origin. `make deploy` sets them for you from your domain.

```
BACKEND_CORS_ORIGINS=["https://capo.example.com"]
FRONTEND_BASE_URL=https://capo.example.com
```

**Registration and SMTP:**

```
# Only these domains may register (needs SMTP). Empty = closed until root adds
# domains/addresses in Settings. Individual addresses are managed in the app, not here.
REGISTRATION_ALLOWED_DOMAINS=example.com,contractor.example.net

# Or a root-only instance, no self-registration, no SMTP needed:
REGISTRATION_DISABLED=true

# SMTP, required when a domain allowlist is set:
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USERNAME=your-smtp-username
SMTP_PASSWORD=your-smtp-password
SMTP_FROM=no-reply@example.com       # a mailbox on YOUR sending domain
SMTP_TLS=starttls                    # starttls (587) | ssl (465) | none (trusted local relay)
```

**Deliverability is your infrastructure, not Capo's.** Set **SPF** and **DKIM** (and
ideally **DMARC**) records on your sending domain so mailbox providers accept mail from
your `SMTP_FROM` address, otherwise verification emails are likely spam-filtered or
rejected. A send failure is non-fatal. The account is still created (unverified), the
failure is recorded in the security audit log (`email_send_failed`), and the user can
retry from the resend-verification path.

### Fail-closed startup checks

On launch the API runs a preflight and refuses to start (with a clear message per
problem) unless all of these hold:

- `SECRET_KEY` is present and strong (not empty, not a dev default).
- `POSTGRES_PASSWORD` is not the dev default (`capo`) and is long enough.
- A TLS choice is made (`SITE_ADDRESS` and `CADDY_TLS`), never silently skipped.
- `BACKEND_CORS_ORIGINS` is an HTTPS origin (no dev or localhost, no plain-http origin).
- `FRONTEND_BASE_URL` is set to your public HTTPS origin (not localhost), so emailed
  verification and password-reset links resolve on your deployment.
- If `REGISTRATION_ALLOWED_DOMAINS` is set (self-registration enabled), SMTP is
  configured (host and from-address, valid TLS mode). An empty allowlist is a valid
  posture, and the instance boots with registration closed.
- A root account exists (otherwise it tells you to bootstrap one).

Nothing starts until the configuration is secure. The deploy script runs this same
preflight before serving, so `make deploy` and the manual path enforce identical
guarantees.

### Operations

```sh
make prod-up      # build and start (or apply config changes)
make prod-down    # stop
docker compose -f docker-compose.prod.yml logs -f caddy   # cert and TLS logs
docker compose -f docker-compose.prod.yml logs -f api     # app logs
```

## Fly.io (a lower-setup alternative)

[Fly.io](https://fly.io/docs/) runs the container close to your users with managed
Postgres and TLS at its edge, less server setup than a raw VM. Fly's own docs are
authoritative for account setup, the `flyctl` CLI, and platform specifics. This section
covers only the Capo-specific bits.

> **Cost.** Check Fly's [current pricing](https://fly.io/docs/about/pricing/) before you
> rely on "free". An always-on app plus a Postgres instance can fall outside the free
> allowances and incur a small monthly cost.

**1. Postgres.** Create and attach managed Postgres:

```sh
fly postgres create           # provision a Postgres cluster
fly postgres attach <cluster> # attach it to your app
```

Capo builds its database DSN from `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_USER`,
`POSTGRES_PASSWORD`, and `POSTGRES_DB`. It does not read a `DATABASE_URL`. Set those as
Fly secrets from your attached cluster's connection details.

**2. Secrets and config.** Set the same values the fail-closed preflight requires as Fly
secrets (never commit them):

```sh
fly secrets set \
  SECRET_KEY="$(openssl rand -hex 32)" \
  POSTGRES_HOST=... POSTGRES_PORT=5432 POSTGRES_USER=... POSTGRES_PASSWORD=... POSTGRES_DB=... \
  SITE_ADDRESS=<your-app>.fly.dev \
  FRONTEND_BASE_URL=https://<your-app>.fly.dev \
  BACKEND_CORS_ORIGINS='["https://<your-app>.fly.dev"]' \
  REGISTRATION_ALLOWED_DOMAINS=example.com \
  SMTP_HOST=smtp.example.com SMTP_PORT=587 SMTP_USERNAME=... SMTP_PASSWORD=... SMTP_FROM=no-reply@example.com SMTP_TLS=starttls
```

Omit the SMTP and `REGISTRATION_ALLOWED_DOMAINS` values for a root-only instance.

**3. The TLS wrinkle (the Capo-specific part).** Fly terminates public TLS at its edge
for `<your-app>.fly.dev`. Caddy must therefore not also try to obtain a public Let's
Encrypt certificate for that hostname, because ACME would fail (Fly already owns port 443
for it, so you would be double-terminating). Configure Caddy to secure only the
edge-to-container hop with its internal CA:

```sh
fly secrets set CADDY_TLS=internal   # NOT an ACME email on Fly
```

So on Fly, use `SITE_ADDRESS=<your-app>.fly.dev` and `CADDY_TLS=internal`. The public
trusted certificate is Fly's (at the edge), and Caddy serves the app over its internal-CA
HTTPS behind that edge. Point Fly's service at Caddy's HTTPS port (`443`) in `fly.toml`
and allow the internal self-signed hop (see Fly's
[services and TLS docs](https://fly.io/docs/reference/configuration/#the-services-sections)).
The result preserves Capo's always-TLS posture end to end, with trusted TLS at the public
edge, encryption internally, and no plain HTTP anywhere.

**4. Bootstrap root** once the app is up. Open an interactive shell (the command prompts
for the root password, so it needs a TTY) and run `create-root`:

```sh
fly ssh console
# then, inside the machine:
python -m manage create-root admin@example.com
```

Everything else (fail-closed preflight, no open-registration mode, always-TLS, in-app
allowlist management) behaves exactly as on a self-hosted VM.

## Backups

**Backups are your responsibility and your choice.** Capo does not build, bundle, or
impose a backup mechanism. Use whatever fits your host, such as managed-database
snapshots, a `pg_dump` cron shipped to object storage, or volume snapshots.

**What is worth backing up.** By design Capo holds little sensitive data. Methodology
coverage state and policy-compliant notes are largely reconstructable work-in-progress.
The data with real value-at-loss is the **forensic trails**, which are append-only and
cannot be reconstructed after the fact:

- `notes_policy_acknowledgments`, who accepted which policy version and when (kept with
  an identity snapshot so it survives user deletion).
- `audit_log`, the security event record (logins, role changes, deletions, registration
  and verification, settings changes, rate-limit hits).

If you back up nothing else, back up those two tables.

### Simple `pg_dump` example (adapt to your own cron and storage)

Full database (recommended, small, and captures everything):

```sh
docker compose -f docker-compose.prod.yml exec -T db \
  pg_dump -U capo -d capo --format=custom \
  > "capo-$(date +%F).dump"
```

Restore into a fresh database with `pg_restore`. Use your real `POSTGRES_USER` and
`POSTGRES_DB` if you changed them in `.env.prod`.

High-value forensic subset only (the two trail tables):

```sh
docker compose -f docker-compose.prod.yml exec -T db \
  pg_dump -U capo -d capo \
  -t notes_policy_acknowledgments -t audit_log \
  > "capo-trails-$(date +%F).sql"
```

Wire either command into your own scheduler and ship the output to storage you control.
Encrypt backups at rest, since they contain the audit trail. Capo intentionally bakes no
cron or backup tooling into the artifact.
