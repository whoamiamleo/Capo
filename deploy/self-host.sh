#!/usr/bin/env bash
#
# Capo — provider-agnostic self-host deploy + reconfigure.
#
# Runs ON your VM/VPS. It stands up a SECURE production Capo instance and can be
# re-run to reconfigure. It makes the secure path easy and NEVER enables an
# insecure configuration: always TLS, always strong auto-generated secrets, always
# allowlist-restricted registration. The prod stack's fail-closed preflight remains
# authoritative — this script guides you to satisfy it and never bypasses it.
#
# It does NOT provision servers and does NOT manage DNS. It assumes Docker +
# Docker Compose v2 are installed (it checks; it never installs system packages).
#
#   Fresh install:   ./deploy/self-host.sh          (or: make deploy)
#   Reconfigure:     ./deploy/self-host.sh reconfigure   (or: make reconfigure)
#
# Re-running with an existing .env.prod auto-offers reconfigure (secrets preserved).
set -euo pipefail

# --- Paths (overridable for testing; default to the repo root) --------------
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${CAPO_ENV_FILE:-$ROOT_DIR/.env.prod}"
COMPOSE_FILE="${CAPO_COMPOSE_FILE:-$ROOT_DIR/docker-compose.prod.yml}"
COMPOSE=(docker compose -f "$COMPOSE_FILE")

MODE="${1:-auto}"   # auto | reconfigure

# --- Output helpers (no secrets are ever printed) ---------------------------
die()  { printf 'ERROR: %s\n' "$1" >&2; exit 1; }
say()  { printf '%s\n' "$1"; }
head2() { printf '\n=== %s ===\n' "$1"; }

trim() { local s="$1"; s="${s#"${s%%[![:space:]]*}"}"; s="${s%"${s##*[![:space:]]}"}"; printf '%s' "$s"; }

# --- Dependency checks (never auto-install) ---------------------------------
require_tools() {
  command -v docker >/dev/null 2>&1 || die \
    "Docker is not installed. Install Docker Engine (https://docs.docker.com/engine/install/) and re-run. This script never installs system packages."
  docker compose version >/dev/null 2>&1 || die \
    "Docker Compose v2 is not available ('docker compose'). Install/upgrade it (https://docs.docker.com/compose/install/) and re-run."
}

# --- Secret generation (strong, random; the deployer never sees or sets these) ---
gen_secret() {  # $1 = number of random bytes -> lowercase hex
  local n="$1"
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "$n"
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c 'import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))' "$n"
  else
    head -c "$n" /dev/urandom | od -An -tx1 | tr -d ' \n'
  fi
}

# --- .env.prod read/write ---------------------------------------------------
# Docker Compose expands "$NAME" inside an unquoted env-file value from the
# host's environment, so a password holding "$" would reach the container
# changed. A value that could be misread is therefore quoted. Single quotes are
# literal, and a value that itself holds a single quote is double-quoted with \,
# \" and $$ escaped. Plain values stay unquoted.
env_encode() {
  local v="$1"
  case "$v" in
    *\$*|*\'*|*\#*|\"*|" "*|*" "|"	"*|*"	")
      if [[ "$v" != *\'* ]]; then printf "'%s'" "$v"; return; fi
      v="${v//\\/\\\\}"; v="${v//\"/\\\"}"; v="${v//\$/\$\$}"
      printf '"%s"' "$v";;
    *) printf '%s' "$v";;
  esac
}

env_decode() {
  local v="$1"
  if [[ "$v" == \'*\' && ${#v} -ge 2 ]]; then
    v="${v:1:${#v}-2}"
  elif [[ "$v" == \"*\" && ${#v} -ge 2 ]]; then
    # One pass, the exact inverse of env_encode. A backslash keeps the next
    # character as it is, and "$$" is one "$".
    local inner="${v:1:${#v}-2}" out="" i=0 c
    while (( i < ${#inner} )); do
      c="${inner:i:1}"
      if [[ "$c" == "\\" && $((i + 1)) -lt ${#inner} ]]; then
        out+="${inner:i+1:1}"; i=$((i + 2)); continue
      fi
      if [[ "$c" == '$' && "${inner:i+1:1}" == '$' ]]; then
        out+='$'; i=$((i + 2)); continue
      fi
      out+="$c"; i=$((i + 1))
    done
    v="$out"
  fi
  printf '%s' "$v"
}

# set_env KEY VALUE replaces KEY=... in place, or appends it. Values are written
# encoded (above), never echoed to the terminal, so secrets never leak to
# stdout or logs.
set_env() {
  local key="$1" val tmp
  val="$(env_encode "$2")"
  tmp="$(mktemp)"
  if grep -qE "^${key}=" "$ENV_FILE" 2>/dev/null; then
    # The value goes through the environment, not `awk -v`, which would expand
    # backslash escapes and corrupt a secret such as a password with a "\n".
    CAPO_SET_ENV_VALUE="$val" awk -v k="$key" '
      BEGIN{done=0; v=ENVIRON["CAPO_SET_ENV_VALUE"]}
      (!done && index($0, k"=")==1){ print k"="v; done=1; next }
      { print }
    ' "$ENV_FILE" >"$tmp"
  else
    cp "$ENV_FILE" "$tmp"
    printf '%s=%s\n' "$key" "$val" >>"$tmp"
  fi
  mv "$tmp" "$ENV_FILE"
  chmod 600 "$ENV_FILE"
}

get_env() { env_decode "$(grep -E "^$1=" "$ENV_FILE" 2>/dev/null | head -1 | cut -d= -f2-)"; }

write_base_env() {  # writes a fresh .env.prod with strong secrets + empty deployer fields
  local sk dbpw
  sk="$(gen_secret 32)"    # 64 hex chars
  dbpw="$(gen_secret 24)"  # 48 hex chars
  umask 077
  {
    printf '%s\n' "# Capo production config — generated by deploy/self-host.sh."
    printf '%s\n' "# Secrets below are strong + random; never commit or share this file."
    printf '%s\n' "# Deploy-level settings are managed by re-running the script (make reconfigure)."
    printf '%s\n' ""
    printf '%s\n' "# --- Secrets (generated — do not edit) ---"
    printf 'SECRET_KEY=%s\n' "$sk"
    printf '%s\n' "POSTGRES_USER=capo"
    printf 'POSTGRES_PASSWORD=%s\n' "$dbpw"
    printf '%s\n' "POSTGRES_DB=capo"
    printf '%s\n' ""
    printf '%s\n' "# --- TLS / front door (always HTTPS) ---"
    printf '%s\n' "SITE_ADDRESS="
    printf '%s\n' "CADDY_TLS="
    printf '%s\n' "BACKEND_CORS_ORIGINS="
    printf '%s\n' ""
    printf '%s\n' "# --- Registration (always allowlist-restricted; no open mode) ---"
    printf '%s\n' "REGISTRATION_ALLOWED_DOMAINS="
    printf '%s\n' "REGISTRATION_DISABLED=false"
    printf '%s\n' ""
    printf '%s\n' "# --- SMTP (required for self-registration + verification) ---"
    printf '%s\n' "SMTP_HOST="
    printf '%s\n' "SMTP_PORT=587"
    printf '%s\n' "SMTP_USERNAME="
    printf '%s\n' "SMTP_PASSWORD="
    printf '%s\n' "SMTP_FROM="
    printf '%s\n' "SMTP_TLS=starttls"
  } >"$ENV_FILE"
  chmod 600 "$ENV_FILE"
}

# --- Prompt helpers (prompts go to stderr; secrets read silently) -----------
ask() {  # ask "message" VARNAME  — free-text (may be empty)
  local msg="$1" __var="$2" ans
  read -r -p "$msg" ans || die "input stream closed"
  printf -v "$__var" '%s' "$(trim "$ans")"
}

ask_required() {  # non-empty
  local msg="$1" __var="$2" ans
  while :; do
    read -r -p "$msg" ans || die "input stream closed"
    ans="$(trim "$ans")"
    [ -n "$ans" ] && break
    say "  A value is required." >&2
  done
  printf -v "$__var" '%s' "$ans"
}

ask_secret() {  # read without echo
  local msg="$1" __var="$2" ans
  read -r -s -p "$msg" ans || die "input stream closed"
  printf '\n' >&2
  printf -v "$__var" '%s' "$ans"
}

ask_choice() {  # ask_choice "message" VARNAME opt1 opt2 ...  (no default)
  ask_choice_default "$1" "$2" "" "${@:3}"
}

ask_choice_default() {  # ask_choice_default "message" VARNAME DEFAULT opt1 opt2 ...
  local msg="$1" __var="$2" default="$3"; shift 3
  local valid=("$@") ans ok
  while :; do
    read -r -p "$msg" ans || die "input stream closed"
    ans="$(trim "$ans")"; ok=""
    [ -z "$ans" ] && [ -n "$default" ] && ans="$default"
    for o in "${valid[@]}"; do [ "$ans" = "$o" ] && ok=1 && break; done
    [ -n "$ok" ] && break
    say "  Please enter one of: ${valid[*]}" >&2
  done
  printf -v "$__var" '%s' "$ans"
}

# --- Interactive sections ---------------------------------------------------
# Sets SITE_ADDRESS / CADDY_TLS / BACKEND_CORS_ORIGINS. Both options are TLS.
TLS_MODE=""
choose_tls() {
  head2 "TLS — how should Capo present HTTPS?"
  say "Both options encrypt all traffic. Pick the one that matches your setup:"
  say "  1) Public domain  → automatic trusted certificate (Let's Encrypt)."
  say "  2) No domain / internal / sandboxed → self-signed certificate."
  say "     (labs, air-gapped, internal networks). Traffic is still encrypted;"
  say "     browsers show a one-time trust warning; there is no public-CA identity."
  local pick host le
  ask_choice "Choose 1 or 2: " pick 1 2
  if [ "$pick" = "1" ]; then
    ask_required "Public domain (e.g. capo.example.com): " host
    ask_required "Contact email for Let's Encrypt (e.g. you@example.com): " le
    set_env SITE_ADDRESS "$host"
    set_env CADDY_TLS "$le"
    TLS_MODE="public domain (Let's Encrypt trusted cert)"
  else
    ask_required "Host or IP you'll browse to (e.g. capo.internal or 203.0.113.10): " host
    set_env SITE_ADDRESS "$host"
    set_env CADDY_TLS "internal"
    TLS_MODE="self-signed cert (internal/no-domain)"
  fi
  # The browser-facing HTTPS origin backs the WebSocket origin check + CORS.
  set_env BACKEND_CORS_ORIGINS "[\"https://$host\"]"
  # ...and is where emailed verification / password-reset links must point, so the
  # links resolve on the real domain instead of localhost. Same source as CORS.
  set_env FRONTEND_BASE_URL "https://$host"
}

# Backfill FRONTEND_BASE_URL from SITE_ADDRESS for an older .env.prod that predates
# it (e.g. a reconfigure that only touched SMTP). Without this, emailed links would
# stay at the localhost default and the fail-closed preflight would refuse to boot.
ensure_public_base_url() {
  if [ -z "$(get_env FRONTEND_BASE_URL)" ]; then
    local host
    host="$(get_env SITE_ADDRESS)"
    [ -n "$host" ] && set_env FRONTEND_BASE_URL "https://$host"
  fi
}

# Sets SMTP_* (or leaves them empty) and SMTP_CONFIGURED.
SMTP_CONFIGURED=0
choose_smtp() {
  head2 "SMTP — outbound email for self-registration"
  say "Verification emails let users self-register and confirm their address."
  say "  1) Configure SMTP now (needs credentials from your email provider)."
  say "  2) Skip → root-only instance: only the root account exists; no one else can"
  say "     self-register until you add SMTP later (re-run: make reconfigure)."
  local pick host port user from tlsmode pw
  ask_choice "Choose 1 or 2: " pick 1 2
  if [ "$pick" = "1" ]; then
    ask_required "SMTP host (e.g. smtp.example.com): " host
    ask "SMTP port [587]: " port; [ -n "$port" ] || port=587
    ask_required "SMTP username: " user
    ask_secret   "SMTP password: " pw
    ask_required "From address (e.g. no-reply@example.com): " from
    say "  Transport: 1) starttls (587)  2) ssl (465)  3) none (trusted local relay)"
    ask_choice_default "Choose 1, 2, or 3 [1]: " tlsmode 1 1 2 3
    case "$tlsmode" in 2) tlsmode=ssl;; 3) tlsmode=none;; *) tlsmode=starttls;; esac
    set_env SMTP_HOST "$host"
    set_env SMTP_PORT "$port"
    set_env SMTP_USERNAME "$user"
    set_env SMTP_PASSWORD "$pw"
    set_env SMTP_FROM "$from"
    set_env SMTP_TLS "$tlsmode"
    SMTP_CONFIGURED=1
  else
    # Leave SMTP_* empty → root-only. Clear any previously-set SMTP on reconfigure.
    set_env SMTP_HOST ""
    set_env SMTP_USERNAME ""
    set_env SMTP_PASSWORD ""
    set_env SMTP_FROM ""
    SMTP_CONFIGURED=0
    # Registration needs email for verification, so an env domain allowlist
    # without SMTP fails the preflight. Close it, and say what was closed.
    local had_domains
    had_domains="$(get_env REGISTRATION_ALLOWED_DOMAINS)"
    if [ -n "$had_domains" ]; then
      set_env REGISTRATION_ALLOWED_DOMAINS ""
      say "Without SMTP, self-registration is closed. Removed the domain allowlist"
      say "($had_domains). Set it again in the app (root → Settings) once SMTP is back."
    fi
  fi
}

# Sets REGISTRATION_ALLOWED_DOMAINS (domains only — individual emails are in-app,
# managed in root Settings). Only meaningful when SMTP is configured; otherwise the
# instance is root-only and setting an env allowlist would fail the preflight
# (registration-enabled-without-SMTP), so we deliberately leave it empty.
ALLOW_EMAILS=""
choose_registration() {
  head2 "Registration allowlist"
  say "Registration is ALWAYS restricted to an allowlist — there is no open mode."
  if [ "$SMTP_CONFIGURED" -ne 1 ]; then
    set_env REGISTRATION_ALLOWED_DOMAINS ""
    say "SMTP was skipped, so this is a ROOT-ONLY instance: no one can self-register"
    say "until you configure SMTP (make reconfigure). Skipping the allowlist for now —"
    say "you can set it later in the app (root → Settings) once SMTP is configured."
    return
  fi
  say "An email may register if its DOMAIN is allowed OR its exact ADDRESS is allowed."
  local domains
  ask "Allowed email domains, comma-separated (blank for none): " domains
  ask "Allowed individual emails, comma-separated (blank for none): " ALLOW_EMAILS
  set_env REGISTRATION_ALLOWED_DOMAINS "$domains"
  if [ -z "$domains" ] && [ -z "$ALLOW_EMAILS" ]; then
    say "Both blank → registration is CLOSED (only root). You can add domains and"
    say "individual addresses anytime in the app (root → Settings)."
  fi
}

# --- Orchestration (reuses the existing prod stack + preflight + manage) -----
preflight_gate() {
  # Run the SAME fail-closed config preflight the serve path uses (env-only, no DB),
  # so a bad value is caught with actionable messages BEFORE we bootstrap/serve.
  # This does not bypass or weaken the preflight — it is the preflight.
  head2 "Validating configuration (fail-closed preflight)"
  if ! "${COMPOSE[@]}" run --rm --no-deps --entrypoint python api -m preflight; then
    die "Configuration did not pass the security preflight (see the messages above). Fix and re-run — nothing insecure was started."
  fi
}

bootstrap_and_serve() {
  local email="$1" company="$2"
  head2 "Building production images"
  "${COMPOSE[@]}" build
  ensure_public_base_url
  preflight_gate
  head2 "Bootstrapping the root account"
  say "You'll be asked to set the root password (entered on this terminal)."
  "${COMPOSE[@]}" run --rm api python -m manage create-root "$email" --company "$company"
  head2 "Starting the production stack"
  "${COMPOSE[@]}" up -d
  verify_up
}

verify_up() {
  # The serve path re-runs the preflight (+ require-root) fail-closed. Confirm the
  # api container actually came up rather than exiting on a failed check.
  sleep 2
  # Not a pipe into `grep -q`: under pipefail, grep exiting early can make the
  # pipeline fail and misreport a running stack as down.
  if grep -q api <<<"$("${COMPOSE[@]}" ps --status running api 2>/dev/null)"; then
    return 0
  fi
  say "The API container is not running — it may have failed the fail-closed checks." >&2
  say "Inspect: docker compose -f \"$COMPOSE_FILE\" logs api" >&2
  return 1
}

report() {  # $1 = "installed" | "reconfigured"
  local host reg
  host="$(get_env SITE_ADDRESS)"
  head2 "Capo ${1}"
  say "URL:          https://${host}"
  say "TLS:          ${TLS_MODE:-unchanged}"
  # Read SMTP from what is on disk: a reconfigure that only touched TLS (or just
  # restarted) never asked about SMTP, so the in-memory flag would be wrong.
  if [ -n "$(get_env SMTP_HOST)" ]; then
    say "SMTP:         configured (self-registration + email verification enabled)"
    reg="$(get_env REGISTRATION_ALLOWED_DOMAINS)"
    if [ -n "$reg" ]; then
      say "Registration: restricted to domains: ${reg}"
    else
      say "Registration: no domains set here. Root manages the allowlist in Settings,"
      say "              so registration may already be open to what root added there."
    fi
    if [ -n "$ALLOW_EMAILS" ]; then
      say ""
      say "You listed individual addresses: ${ALLOW_EMAILS}"
      say "Add them in the app after first login (root → Settings → Registration"
      say "allowlist) — individual addresses are managed in-app, not by this script."
    fi
  else
    say "SMTP:         not configured → ROOT-ONLY instance (no self-registration yet)"
    say "Registration: root-only until SMTP is configured (make reconfigure)"
  fi
  say ""
  say "Next steps:"
  say "  • Point your browser at https://${host} and sign in as the root account."
  if [ "$TLS_MODE" = "self-signed cert (internal/no-domain)" ]; then
    say "  • Self-signed cert: your browser shows a one-time trust warning — accept it."
  fi
  say "  • The prod stack is fail-closed: it refuses to start on insecure config."
  say "  • Secrets live in .env.prod (mode 600, gitignored) — never commit or share it."
}

# --- Flows ------------------------------------------------------------------
first_run() {
  head2 "Capo — first-time secure deploy"
  say "This generates strong secrets automatically (you never see or set them),"
  say "always uses TLS, and keeps registration allowlist-restricted."
  write_base_env
  say "Wrote $ENV_FILE with strong auto-generated secrets (mode 600)."
  choose_tls
  choose_smtp
  choose_registration
  head2 "Root account"
  local email company
  ask_required "Root admin email (login for the single root account): " email
  ask_required "Company / organization name: " company
  bootstrap_and_serve "$email" "$company"
  report "installed"
}

reconfigure() {
  [ -f "$ENV_FILE" ] || die "No $ENV_FILE found — run a first-time deploy instead: ./deploy/self-host.sh"
  head2 "Capo — reconfigure (existing install detected)"
  say "Existing secrets are PRESERVED (regenerating would break sessions + the DB)."
  say "In-app config (registration allowlist, notes policy) is managed in the app"
  say "(root → Settings), not here. This updates deploy-level config only."
  say "  1) Update SMTP"
  say "  2) Update TLS (switch domain <-> self-signed)"
  say "  3) Update both"
  say "  4) Just rebuild + restart the stack"
  local pick
  ask_choice "Choose 1-4: " pick 1 2 3 4
  case "$pick" in
    1) choose_smtp ;;
    2) choose_tls ;;
    3) choose_smtp; choose_tls ;;
    4) : ;;
  esac
  head2 "Applying — rebuild + restart"
  "${COMPOSE[@]}" build
  ensure_public_base_url
  preflight_gate
  "${COMPOSE[@]}" up -d
  verify_up
  report "reconfigured"
}

main() {
  require_tools
  case "$MODE" in
    reconfigure) reconfigure ;;
    auto)
      if [ -f "$ENV_FILE" ]; then
        say "Existing $ENV_FILE detected — entering reconfigure (secrets preserved)."
        reconfigure
      else
        first_run
      fi
      ;;
    *) die "Unknown mode '$MODE'. Usage: ./deploy/self-host.sh [reconfigure]" ;;
  esac
}

main
