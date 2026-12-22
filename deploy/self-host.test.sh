#!/usr/bin/env bash
#
# Tests for deploy/self-host.sh. Runs the real script with a STUBBED `docker` (so
# no containers are built or started) and asserts on the .env.prod it produces and
# on its behavior. Verifies: strong secrets, always-TLS (incl. self-signed as a
# valid TLS path), SMTP/allowlist wiring, reconfigure preserves secrets and never
# touches the allowlist, no insecure mode is reachable, secrets never leak to
# output, .env.prod perms are 600, and the fail-closed preflight is not bypassed.
#
# No real Docker, no dev DB, no network. Safe + isolated (all state in a temp dir).
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEPLOY_SCRIPT="$SCRIPT_DIR/self-host.sh"

WORK="$(mktemp -d)"
STUB_DIR="$WORK/bin"
STUB_LOG="$WORK/docker.log"
mkdir -p "$STUB_DIR"

cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT

PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); printf '  [PASS] %s\n' "$1"; }
bad()  { FAIL=$((FAIL+1)); printf '  [FAIL] %s\n' "$1"; }
assert_grep()    { if grep -qE "$2" "$1"; then ok "$3"; else bad "$3 (missing /$2/ in $1)"; fi; }
assert_grep_F()  { if grep -qF -- "$2" "$1"; then ok "$3"; else bad "$3"; fi; }
assert_absent_F(){ if grep -qF -- "$2" "$1"; then bad "$3 (unexpected '$2')"; else ok "$3"; fi; }

# GNU stat first. GNU "stat -f" means filesystem status and succeeds with the
# wrong output, while BSD stat rejects "-c", so this order works on both.
file_perms() { stat -c '%a' "$1" 2>/dev/null || stat -f '%Lp' "$1" 2>/dev/null; }

# --- The docker stub --------------------------------------------------------
cat >"$STUB_DIR/docker" <<'STUB'
#!/usr/bin/env bash
echo "docker $*" >> "$STUB_LOG"
if [ "${1:-}" = "compose" ]; then
  case " $* " in
    *" version "*)
      [ -n "${STUB_COMPOSE_FAIL:-}" ] && exit 1
      echo "Docker Compose version v2.30.0 (stub)"; exit 0;;
  esac
  action=""
  for a in "$@"; do
    case "$a" in build|run|up|down|ps) action="$a"; break;; esac
  done
  case "$action" in
    ps) echo "capo-prod-api-1   running   api"; exit 0;;
    run)
      case " $* " in
        *" -m preflight "*|*" preflight ")
          [ -n "${STUB_PREFLIGHT_FAIL:-}" ] && { echo "preflight: insecure config" >&2; exit 1; };;
      esac
      exit 0;;
    *) exit 0;;
  esac
fi
exit 0
STUB
chmod +x "$STUB_DIR/docker"

run_script() {  # run_script <ENVFILE> <MODE|""> <inputs-as-newline-string>  -> sets OUT, RC
  local envfile="$1" mode="$2" inputs="$3"
  OUT="$(printf '%s' "$inputs" \
    | env PATH="$STUB_DIR:$PATH" STUB_LOG="$STUB_LOG" \
          STUB_PREFLIGHT_FAIL="${STUB_PREFLIGHT_FAIL:-}" STUB_COMPOSE_FAIL="${STUB_COMPOSE_FAIL:-}" \
          CAPO_ENV_FILE="$envfile" CAPO_COMPOSE_FILE="$SCRIPT_DIR/../docker-compose.prod.yml" \
          bash "$DEPLOY_SCRIPT" $mode 2>&1)"
  RC=$?
  return 0
}

# ===========================================================================
echo "== Test 1: first-run — public domain + SMTP + allowlist =="
ENV1="$WORK/env1"; : >"$STUB_LOG"
IN1=$'1\ncapo.example.com\nops@example.com\n1\nsmtp.example.com\n\napikey\nsMtp-P@ss-123\nno-reply@example.com\n1\nexample.com,contractor.example\nvip@example.com\nroot@example.com\nAcme Inc\n'
run_script "$ENV1" "" "$IN1"
[ "$RC" -eq 0 ] && ok "script exited 0" || bad "script exit ($RC)"
assert_grep    "$ENV1" '^SECRET_KEY=[0-9a-f]{64}$'         "strong SECRET_KEY (64 hex)"
assert_grep    "$ENV1" '^POSTGRES_PASSWORD=[0-9a-f]{48}$'  "strong POSTGRES_PASSWORD (48 hex)"
assert_grep_F  "$ENV1" 'SITE_ADDRESS=capo.example.com'     "SITE_ADDRESS set"
assert_grep_F  "$ENV1" 'CADDY_TLS=ops@example.com'         "CADDY_TLS = Let's Encrypt email"
assert_grep_F  "$ENV1" 'BACKEND_CORS_ORIGINS=["https://capo.example.com"]' "CORS = https origin"
assert_grep_F  "$ENV1" 'SMTP_HOST=smtp.example.com'        "SMTP_HOST set"
assert_grep_F  "$ENV1" 'SMTP_PORT=587'                     "SMTP_PORT default 587"
assert_grep_F  "$ENV1" 'SMTP_FROM=no-reply@example.com'    "SMTP_FROM set"
assert_grep_F  "$ENV1" 'SMTP_TLS=starttls'                 "SMTP_TLS starttls"
assert_grep_F  "$ENV1" 'REGISTRATION_ALLOWED_DOMAINS=example.com,contractor.example' "domains allowlist set"
assert_grep_F  "$ENV1" 'REGISTRATION_DISABLED=false'       "REGISTRATION_DISABLED false"
[ "$(file_perms "$ENV1")" = "600" ] && ok ".env.prod mode 600" || bad ".env.prod perms=$(file_perms "$ENV1")"
# Secrets must NOT leak to output.
SK="$(grep '^SECRET_KEY=' "$ENV1" | cut -d= -f2-)"
DBPW="$(grep '^POSTGRES_PASSWORD=' "$ENV1" | cut -d= -f2-)"
case "$OUT" in *"$SK"*) bad "SECRET_KEY leaked to output";; *) ok "SECRET_KEY not in output";; esac
case "$OUT" in *"$DBPW"*) bad "DB password leaked to output";; *) ok "DB password not in output";; esac
case "$OUT" in *"sMtp-P@ss-123"*) bad "SMTP password leaked to output";; *) ok "SMTP password not in output";; esac
# Orchestration reused the prod stack correctly.
assert_grep_F  "$STUB_LOG" 'compose -f' "used docker compose -f prod file"
assert_grep    "$STUB_LOG" 'manage create-root root@example.com --company Acme Inc' "create-root invoked with email+company"
assert_grep    "$STUB_LOG" '(^| )up -d' "brought the stack up"
assert_grep    "$STUB_LOG" '\-m preflight' "ran the fail-closed preflight"

echo "== Test 2: first-run — self-signed (internal) + skip SMTP =="
ENV2="$WORK/env2"; : >"$STUB_LOG"
IN2=$'2\n203.0.113.10\n2\nroot@lab.local\nLab\n'
run_script "$ENV2" "" "$IN2"
[ "$RC" -eq 0 ] && ok "script exited 0" || bad "script exit ($RC)"
assert_grep_F  "$ENV2" 'SITE_ADDRESS=203.0.113.10'         "SITE_ADDRESS = host/IP"
assert_grep_F  "$ENV2" 'CADDY_TLS=internal'                "self-signed IS TLS (CADDY_TLS=internal)"
assert_grep_F  "$ENV2" 'BACKEND_CORS_ORIGINS=["https://203.0.113.10"]' "CORS = https origin"
assert_grep    "$ENV2" '^SMTP_HOST=$'                       "SMTP left unconfigured (root-only)"
assert_grep    "$ENV2" '^REGISTRATION_ALLOWED_DOMAINS=$'    "no env allowlist when SMTP skipped (preflight-safe)"
assert_absent_F "$ENV2" 'http://'                          "never plain HTTP anywhere in .env.prod"
assert_grep    "$ENV2" '^SECRET_KEY=[0-9a-f]{64}$'          "strong SECRET_KEY even in self-signed path"

echo "== Test 3: reconfigure — update SMTP, PRESERVE secrets, don't touch allowlist =="
ENV3="$WORK/env3"
{
  echo "SECRET_KEY=$(printf 'a%.0s' $(seq 1 64))"
  echo "POSTGRES_USER=capo"
  echo "POSTGRES_PASSWORD=$(printf 'b%.0s' $(seq 1 48))"
  echo "POSTGRES_DB=capo"
  echo "SITE_ADDRESS=lab.internal"
  echo "CADDY_TLS=internal"
  echo 'BACKEND_CORS_ORIGINS=["https://lab.internal"]'
  echo "REGISTRATION_ALLOWED_DOMAINS=example.org"
  echo "REGISTRATION_DISABLED=false"
  echo "SMTP_HOST="
  echo "SMTP_PORT=587"
  echo "SMTP_USERNAME="
  echo "SMTP_PASSWORD="
  echo "SMTP_FROM="
  echo "SMTP_TLS=starttls"
} >"$ENV3"
chmod 600 "$ENV3"
OLD_SK="$(grep '^SECRET_KEY=' "$ENV3" | cut -d= -f2-)"
OLD_PW="$(grep '^POSTGRES_PASSWORD=' "$ENV3" | cut -d= -f2-)"
: >"$STUB_LOG"
# reconfigure menu "1" (SMTP) -> choose_smtp sub-menu "1" (configure) -> host/port/user/pass/from/transport
IN3=$'1\n1\nsmtp.new.example\n\nuser1\nnewpass\nno-reply@new.example\n1\n'
run_script "$ENV3" "reconfigure" "$IN3"
[ "$RC" -eq 0 ] && ok "reconfigure exited 0" || bad "reconfigure exit ($RC)"
[ "$(grep '^SECRET_KEY=' "$ENV3" | cut -d= -f2-)" = "$OLD_SK" ] && ok "SECRET_KEY preserved" || bad "SECRET_KEY changed!"
[ "$(grep '^POSTGRES_PASSWORD=' "$ENV3" | cut -d= -f2-)" = "$OLD_PW" ] && ok "POSTGRES_PASSWORD preserved" || bad "DB password changed!"
assert_grep_F "$ENV3" 'SMTP_HOST=smtp.new.example'            "SMTP updated"
assert_grep_F "$ENV3" 'REGISTRATION_ALLOWED_DOMAINS=example.org' "allowlist untouched by reconfigure"
[ "$(file_perms "$ENV3")" = "600" ] && ok "perms still 600 after reconfigure" || bad "perms=$(file_perms "$ENV3")"

echo "== Test 4: reconfigure — switch TLS domain -> self-signed, preserve secrets =="
ENV4="$WORK/env4"
{
  echo "SECRET_KEY=$(printf 'c%.0s' $(seq 1 64))"
  echo "POSTGRES_PASSWORD=$(printf 'd%.0s' $(seq 1 48))"
  echo "SITE_ADDRESS=capo.example.com"
  echo "CADDY_TLS=ops@example.com"
  echo 'BACKEND_CORS_ORIGINS=["https://capo.example.com"]'
  echo "REGISTRATION_ALLOWED_DOMAINS="
  echo "SMTP_HOST="
} >"$ENV4"
chmod 600 "$ENV4"
OLD_SK4="$(grep '^SECRET_KEY=' "$ENV4" | cut -d= -f2-)"
: >"$STUB_LOG"
IN4=$'2\n2\n10.0.0.5\n'
run_script "$ENV4" "reconfigure" "$IN4"
[ "$RC" -eq 0 ] && ok "reconfigure exited 0" || bad "reconfigure exit ($RC)"
assert_grep_F "$ENV4" 'SITE_ADDRESS=10.0.0.5'   "TLS switched to self-signed host"
assert_grep_F "$ENV4" 'CADDY_TLS=internal'      "CADDY_TLS now internal (still TLS)"
assert_grep_F "$ENV4" 'BACKEND_CORS_ORIGINS=["https://10.0.0.5"]' "CORS updated to new https origin"
[ "$(grep '^SECRET_KEY=' "$ENV4" | cut -d= -f2-)" = "$OLD_SK4" ] && ok "SECRET_KEY preserved on TLS switch" || bad "SECRET_KEY changed!"

echo "== Test 5: dependency check — Docker Compose missing -> clear error, no stack =="
ENV5="$WORK/env5"; : >"$STUB_LOG"
STUB_COMPOSE_FAIL=1 run_script "$ENV5" "" $'1\ncapo.example.com\nops@example.com\n'
[ "$RC" -ne 0 ] && ok "exits non-zero when compose missing" || bad "should have failed"
case "$OUT" in *"Docker Compose"*) ok "clear compose-missing message";; *) bad "no clear message";; esac
[ ! -f "$ENV5" ] && ok "no .env.prod written when deps missing" || bad ".env.prod created despite missing deps"

echo "== Test 6: fail-closed preflight is NOT bypassed =="
ENV6="$WORK/env6"; : >"$STUB_LOG"
STUB_PREFLIGHT_FAIL=1 run_script "$ENV6" "" "$IN1"
[ "$RC" -ne 0 ] && ok "aborts when preflight fails" || bad "did not abort on failed preflight"
assert_grep    "$STUB_LOG" '\-m preflight' "preflight was actually run"
assert_absent_F "$STUB_LOG" 'up -d'        "stack NOT started when preflight fails"
if grep -q 'manage create-root' "$STUB_LOG"; then bad "create-root ran despite failed preflight"; else ok "root not bootstrapped when preflight fails"; fi

echo "== Test 7: static — no insecure mode exists in the script =="
assert_absent_F "$DEPLOY_SCRIPT" 'REGISTRATION_OPEN'   "no REGISTRATION_OPEN anywhere"
assert_absent_F "$DEPLOY_SCRIPT" 'http://'             "script never emits plain http://"
assert_absent_F "$DEPLOY_SCRIPT" 'set_env CADDY_TLS ""' "never sets an empty CADDY_TLS (no 'no-TLS' path)"
if grep -qiE 'ask[_a-z]*[^\n]*SECRET_KEY|read[^\n]*SECRET_KEY' "$DEPLOY_SCRIPT"; then
  bad "script prompts for SECRET_KEY (should be auto-generated only)"
else ok "SECRET_KEY is auto-generated, never prompted"; fi
if grep -qE 'gen_secret 32' "$DEPLOY_SCRIPT"; then ok "secrets are randomly generated"; else bad "no secret generation found"; fi

base_env() {  # base_env FILE — an existing install with SMTP + a domain allowlist
  {
    echo "SECRET_KEY=$(printf 'e%.0s' $(seq 1 64))"
    echo "POSTGRES_PASSWORD=$(printf 'f%.0s' $(seq 1 48))"
    echo "SITE_ADDRESS=lab.internal"
    echo "CADDY_TLS=internal"
    echo 'BACKEND_CORS_ORIGINS=["https://lab.internal"]'
    echo "FRONTEND_BASE_URL=https://lab.internal"
    echo "REGISTRATION_ALLOWED_DOMAINS=example.org"
    echo "REGISTRATION_DISABLED=false"
    echo "SMTP_HOST=smtp.example.org"
    echo "SMTP_PORT=587"
    echo "SMTP_USERNAME=u"
    echo "SMTP_PASSWORD=p"
    echo "SMTP_FROM=no-reply@example.org"
    echo "SMTP_TLS=starttls"
  } >"$1"
  chmod 600 "$1"
}

echo "== Test 8: reconfigure — skipping SMTP also closes the env allowlist =="
ENV8="$WORK/env8"; base_env "$ENV8"; : >"$STUB_LOG"
run_script "$ENV8" "reconfigure" $'1\n2\n'
[ "$RC" -eq 0 ] && ok "reconfigure exited 0" || bad "reconfigure exit ($RC)"
assert_grep "$ENV8" '^SMTP_HOST=$'                     "SMTP cleared"
assert_grep "$ENV8" '^REGISTRATION_ALLOWED_DOMAINS=$'  "allowlist cleared, so the preflight can pass"
case "$OUT" in *"example.org"*) ok "tells the operator which domains were closed";; *) bad "no mention of the closed domains";; esac

echo "== Test 9: reconfigure — the report reflects SMTP as it is on disk =="
ENV9="$WORK/env9"; base_env "$ENV9"; : >"$STUB_LOG"
run_script "$ENV9" "reconfigure" $'4\n'
[ "$RC" -eq 0 ] && ok "reconfigure exited 0" || bad "reconfigure exit ($RC)"
case "$OUT" in *"SMTP:         configured"*) ok "report says SMTP is configured";; *) bad "report misstates SMTP";; esac
case "$OUT" in *"ROOT-ONLY"*) bad "report wrongly claims a root-only instance";; *) ok "no false root-only claim";; esac

echo "== Test 10: values with backslashes and specials are written verbatim =="
ENV10="$WORK/env10"; base_env "$ENV10"; : >"$STUB_LOG"
TRICKY='a\nb\\c&d|e/f"g'"'"'h$i'
run_script "$ENV10" "reconfigure" "1"$'\n'"1"$'\n'"smtp.example.org"$'\n\n'"user"$'\n'"$TRICKY"$'\n'"no-reply@example.org"$'\n'"1"$'\n'
[ "$RC" -eq 0 ] && ok "reconfigure exited 0" || bad "reconfigure exit ($RC)"
# What the container receives is what counts. Docker Compose expands "$NAME" in
# an unquoted value, so the file must quote it. Resolve it with Compose itself.
REAL_DOCKER="$(command -v docker || true)"
if [ -n "$REAL_DOCKER" ] && "$REAL_DOCKER" compose version >/dev/null 2>&1; then
  printf 'services:\n  t:\n    image: alpine\n    env_file: %s\n' "$ENV10" >"$WORK/c10.yml"
  GOT="$("$REAL_DOCKER" compose -f "$WORK/c10.yml" -p capotest10 config --format json 2>/dev/null \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["t"]["environment"]["SMTP_PASSWORD"].replace("$$","$"), end="")')"
  [ "$GOT" = "$TRICKY" ] && ok "SMTP password reaches the container exactly" \
    || bad "SMTP password mangled for the container: [$GOT]"
else
  echo "  [SKIP] docker compose not available to resolve the env file"
fi

echo "== Test 11: a blank answer takes the [1] default for the SMTP transport =="
ENV11="$WORK/env11"; base_env "$ENV11"; : >"$STUB_LOG"
run_script "$ENV11" "reconfigure" $'1\n1\nsmtp.example.org\n465\nuser\npw\nno-reply@example.org\n\n'
[ "$RC" -eq 0 ] && ok "reconfigure exited 0" || bad "reconfigure exit ($RC)"
assert_grep_F "$ENV11" 'SMTP_TLS=starttls' "blank answer chose starttls"

echo "== Test 12: the summary never claims registration is closed when root may have opened it =="
ENV12="$WORK/env12"; base_env "$ENV12"; : >"$STUB_LOG"
grep -v '^REGISTRATION_ALLOWED_DOMAINS=' "$ENV12" >"$ENV12.tmp"
echo 'REGISTRATION_ALLOWED_DOMAINS=' >>"$ENV12.tmp"; mv "$ENV12.tmp" "$ENV12"
run_script "$ENV12" "reconfigure" $'4\n'
case "$OUT" in *"Registration: closed"*) bad "summary claims registration is closed";; *) ok "summary points at Settings instead";; esac

echo ""
echo "==================  $PASS passed, $FAIL failed  =================="
[ "$FAIL" -eq 0 ] || exit 1
