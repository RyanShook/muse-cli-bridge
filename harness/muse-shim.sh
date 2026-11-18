#!/bin/sh
# muse-shim — run the localhost OpenAI-compatible shim in the foreground.
# Serves http://127.0.0.1:8787/v1 with model "muse-personal".
# Install: ./install.sh copies this to ~/.local/bin/muse-shim.
set -e
exec python3 "${MUSE_BRIDGE_HOME:-$HOME/.local/share/muse-cli-bridge}/muse_shim.py" "$@"
