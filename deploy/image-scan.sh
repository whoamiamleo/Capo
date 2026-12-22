#!/usr/bin/env bash
#
# Scan the production images for known vulnerabilities. Fails on any HIGH or
# CRITICAL finding that is not accepted, with a reason, in
# deploy/trivy-ignore.yaml (both images) or deploy/caddy/govulncheck-allow.txt
# (the Caddy binary).
#
#   * trivy reports OS packages and Go modules in each image.
#   * govulncheck reports which known-vulnerable Go functions are compiled into
#     the Caddy binary, including those in the Go standard library.
#
# Needs Docker and network access (vulnerability databases). Tool versions are
# pinned below.
set -euo pipefail
cd "$(dirname "$0")/.."

TRIVY_IMAGE="aquasec/trivy:0.77.0"
GO_IMAGE="golang:1.27-alpine"
GOVULNCHECK="golang.org/x/vuln/cmd/govulncheck@v1.11.0"

# The Dockerfiles use BuildKit features (COPY --chmod). Without Buildx, docker
# falls back to the legacy builder and fails with a confusing error.
if ! docker buildx version >/dev/null 2>&1; then
  echo "image-scan needs Docker Buildx (BuildKit). Install the buildx plugin." >&2
  exit 1
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

echo "== Building the production images"
docker build -q -f backend/Dockerfile --target base -t capo-scan-api . >/dev/null
docker build -q -f deploy/Caddy.Dockerfile -t capo-scan-caddy . >/dev/null

fail=0
for img in capo-scan-api capo-scan-caddy; do
  echo "== trivy: $img"
  if ! docker run --rm \
      -v /var/run/docker.sock:/var/run/docker.sock \
      -v "$PWD/deploy/trivy-ignore.yaml:/ignore.yaml:ro" \
      "$TRIVY_IMAGE" image --quiet --scanners vuln --severity HIGH,CRITICAL \
      --table-mode detailed --ignorefile /ignore.yaml --exit-code 1 "$img"; then
    fail=1
  fi
done

echo "== govulncheck: Caddy binary"
cid="$(docker create capo-scan-caddy)"
docker cp "$cid:/usr/bin/caddy" "$work/caddy" >/dev/null
docker rm "$cid" >/dev/null
docker run --rm -v "$work:/w" "$GO_IMAGE" \
  sh -c "go install $GOVULNCHECK >/dev/null 2>&1 && govulncheck -mode=binary -format json /w/caddy" \
  >"$work/govulncheck.json"

if ! python3 - "$work/govulncheck.json" deploy/caddy/govulncheck-allow.txt <<'PY'
import json
import sys

stream, allow_file = sys.argv[1], sys.argv[2]
allowed = {
    line.split()[0]
    for line in open(allow_file)
    if line.strip() and not line.startswith("#")
}

decoder, text, pos, found, titles = json.JSONDecoder(), open(stream).read(), 0, set(), {}
while True:
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos >= len(text):
        break
    msg, pos = decoder.raw_decode(text, pos)
    if "osv" in msg:
        titles[msg["osv"]["id"]] = msg["osv"].get("summary", "")
    if "finding" in msg:
        found.add(msg["finding"]["osv"])

new = sorted(found - allowed)
for vuln in new:
    print(f"  NOT ACCEPTED  {vuln}  {titles.get(vuln, '')}")
for vuln in sorted(allowed - found):
    print(f"  note: {vuln} is accepted but no longer found. Remove it from {allow_file}.")
print(f"  {len(found)} found, {len(found & allowed)} accepted, {len(new)} not accepted")
sys.exit(1 if new else 0)
PY
then
  fail=1
fi

if [ "$fail" -ne 0 ]; then
  echo "Image scan FAILED. Fix the finding, or accept it with a reason (see the files above)."
  exit 1
fi
echo "Image scan passed."
