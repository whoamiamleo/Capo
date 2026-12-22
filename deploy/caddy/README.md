# Caddy build

The production image runs a Caddy binary that Capo builds itself, rather than
the one inside the official `caddy:2-alpine` image. The code is the same,
unmodified official release (the version pinned in `go.mod`, currently
v2.11.9), built with the same flags as the official binary. Only two inputs
differ:

- **The Go toolchain.** The binary is compiled with the current patched Go
  release, so it picks up fixes to Go's own `net/http` and related packages
  without waiting for a new Caddy release.
- **Dependency floors.** `go.mod` raises a few of Caddy's dependencies to
  their patched versions (for example `golang.org/x/net`,
  `klauspost/compress`, OpenTelemetry and `go-chi`). `go.sum` pins every
  module's checksum, and `go mod verify` runs during the build.

`deploy/Caddy.Dockerfile` builds the binary in a `golang` stage and copies it
over `/usr/bin/caddy` in the official runtime image. `caddy list-modules`
reports the same 136 standard modules as the official binary.

## Checking it

`make image-scan` (part of `make check`) runs `govulncheck` on the built
binary and fails on any finding not listed, with a reason, in
`govulncheck-allow.txt`. It also runs trivy on both production images against
`../trivy-ignore.yaml`.

## Updating

When Caddy publishes a new release:

1. Bump `github.com/caddyserver/caddy/v2` in `go.mod` to the new tag.
2. Drop any dependency override the new release already meets or exceeds.
   `go mod tidy` never downgrades, so an override left behind is harmless but
   noisy.
3. Run `go mod tidy` with the Go version named in the Dockerfile, then
   `make image-scan`.

Dependabot watches this module and the `golang` base image, so new Caddy
releases and Go patch releases show up as security updates.

## When to go back to the official binary

Once an official Caddy release is built with a Go version and dependencies
that leave `govulncheck` with nothing new to report, delete this directory and
the `caddy` build stage, and use the official image's binary again.
