#!/usr/bin/env bash
# Installs the pinned patched toolchain; refuses on hash mismatch.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
url=$(grep '^url=' "$here/hopter-rustc.lock" | cut -d= -f2-)
want=$(grep '^sha256=' "$here/hopter-rustc.lock" | cut -d= -f2-)
mkdir -p "$here/dl" "$here/root"
[ -f "$here/dl/rust.tar.xz" ] || curl -sL -o "$here/dl/rust.tar.xz" "$url"
got=$(sha256sum "$here/dl/rust.tar.xz" | cut -d' ' -f1)
[ "$got" = "$want" ] || { echo "sha256 mismatch: $got != $want" >&2; exit 1; }
[ -d "$here/root/segstk-rust" ] || tar -xf "$here/dl/rust.tar.xz" -C "$here/root"
rustup toolchain link segstk-rust "$here/root/segstk-rust"
