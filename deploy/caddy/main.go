// Command caddy is stock Caddy, the same program as the official release's
// cmd/caddy, built from go.mod beside it. Capo builds it itself so the binary
// can pick up a patched Go toolchain and patched dependencies before upstream
// cuts a release that carries them. See deploy/caddy/README.md.
package main

import (
	caddycmd "github.com/caddyserver/caddy/v2/cmd"

	// The standard module set, exactly as the official binary includes it.
	_ "github.com/caddyserver/caddy/v2/modules/standard"
)

func main() {
	caddycmd.Main()
}
