#!/usr/bin/env bash
# Build command for the thread-replay workflow:  bash build.sh
# Installs the Python deps and the `delta` CLI (needed by continue_warmed_thread).
# The CLI install mirrors src/delta/install.sh (the "Delta Personal Runner"
# devcontainer feature): the official installer with HOME pointed at a prefix,
# then a symlink. The prefix lives in ./.delta-prefix so it is kept for the run.
set -euo pipefail
cd "$(dirname "$0")"
pip install -r requirements.txt
prefix="$PWD/.delta-prefix"
installer=$(mktemp)
trap 'rm -f "$installer"' EXIT
curl -fsSL https://delta.dev/install.sh -o "$installer"
mkdir -p "$prefix" bin
HOME="$prefix" sh "$installer" --non-interactive
ln -sf "$prefix/.local/bin/delta" bin/delta
bin/delta --version
