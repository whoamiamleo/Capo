# Troubleshooting

Common setup snags and their fixes. For deployment details see [DEPLOY.md](DEPLOY.md),
and for the tester flow see [TESTER-QUICKSTART.md](TESTER-QUICKSTART.md).

### Browser shows a certificate warning

**Symptom.** On a no-domain or internal deploy, the browser warns that the certificate
is not trusted.

**Fix.** Expected. That deploy uses Caddy's internal CA (a self-signed certificate), so
there is no public-CA identity. Accept the one-time warning (Advanced, then proceed).
Traffic is still fully encrypted. For a public padlock, deploy with a domain and Let's
Encrypt instead.

### The methodology dropdown is empty

**Symptom.** On the coverage board there is nothing to bootstrap against.

**Fix.** A fresh deploy seeds OWASP WSTG into its empty catalogue on first boot. If
the dropdown is empty (an older build, the seed did not run, or every methodology was
deleted), seed the running stack once. It is safe to re-run, and it restores the
bundled methodologies over any edits made to them.

```sh
# production
docker compose -f docker-compose.prod.yml exec api python -m seeder   # or: make prod-seed
# development
make seed
```

### Cannot register, or "Registration is not permitted for this email address"

**Symptom.** Self-registration is refused.

**Fix.** Registration is always allowlist-restricted and needs SMTP. Check both:

- Your email's domain or exact address is on the allowlist (root, then Settings).
- SMTP is configured. Without it, self-registration cannot complete and the instance
  stays root-only.

If you cannot use email at all, root can create your account from the host with
`create-user`. See [Account management](DEPLOY.md#account-management-no-smtp-required).

### Login does not stick, you get signed out immediately

**Symptom.** In local development you sign in but are logged out on the next page, often
when using a LAN IP or a custom hostname over plain HTTP.

**Fix.** The session cookie is `Secure`, so over plain HTTP the browser only sends it in
a secure context, which means `localhost`. Open the dev app at `http://localhost:5173`,
not a LAN IP or custom hostname. The dev stack listens on this machine only, since its
database uses a well-known password. To reach it from another machine, use the HTTPS
production stack. On a network you trust, you can instead set `DEV_BIND_ADDRESS=0.0.0.0`
and `COOKIE_SECURE=false` for the API and frontend (the database stays on loopback).

### No "New engagement" form, cannot create an engagement

**Symptom.** The Engagements page has no create form.

**Fix.** Creating engagements requires the **lead**, **admin**, or **root** role.
Consultants only work engagements they are added to. Ask root or an admin to set your
role (admin Users screen) or add you to an engagement.

### An engagement returns "not found" (404)

**Symptom.** A link or id gives 404 even though the engagement exists.

**Fix.** Non-members get a 404 by design, so membership is never leaked. A manager or
admin has to add you as a member of that engagement.

### The board shows "Offline" and does not update live

**Symptom.** The live indicator reads Offline and changes do not appear until you
refresh.

**Fix.** The WebSocket reconnects on its own, so a brief Offline is normal. If it stays
Offline, confirm your reverse proxy forwards `/ws` (the production Caddy config does).
Note that being removed from the engagement or signing out elsewhere closes the socket
on purpose, and that one account may keep at most five live connections open on one
engagement (`WS_MAX_CONNECTIONS_PER_USER`), so a sixth tab stays Offline.

### Saving anything fails with "Cross-origin request refused" (HTTP 403)

**Symptom.** Pages load, but every change fails with a 403, and the board stays Offline.

**Fix.** The address in your browser bar is not listed in `BACKEND_CORS_ORIGINS`. The
server refuses writes and live updates from any other origin, to stop cross-site
requests. Open Capo at the exact origin you configured (scheme, host and port), or add
that origin to `BACKEND_CORS_ORIGINS` and restart. In development that means
`http://localhost:5173`, not `http://127.0.0.1:5173`.

### "Too many attempts" (HTTP 429)

**Symptom.** Login or registration is rejected with a rate-limit message.

**Fix.** Expected under repeated attempts. Auth endpoints allow 10 per minute per IP, and
registration allows 5 per hour per IP and per email. Wait for the window to pass and try
again.

### Forgot password and there is no SMTP

**Symptom.** "Forgot password?" cannot email you because the instance has no mail server.
In production the request sends nothing, and no link is written to the logs.

**Fix.** Root can mint a reset link or set a password directly from the host with
`reset-link` or `set-password`. See
[Account management](DEPLOY.md#account-management-no-smtp-required).
