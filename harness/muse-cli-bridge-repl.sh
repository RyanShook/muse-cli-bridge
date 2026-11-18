#!/bin/sh
# muse-cli-bridge-repl — the bespoke muse_mac.py terminal harness (prompt-mediated
# tool loop, permission gates, JSONL transcripts, /threads /switch /new).
#
# This is exactly what `muse-cli-bridge` ran until 2026-11-13, when the muse-cli-bridge name moved to the OpenCode entry (harness/muse-cli-bridge.sh). Nothing
# about the REPL changed: it talks to the same single shared thread in
# ~/.local/state/muse-cli-bridge/thread.json that muse-shim uses.
# Install: copy to ~/.local/bin/muse-cli-bridge-repl and chmod +x.
if [ -x /opt/homebrew/bin/python3 ]; then P=/opt/homebrew/bin/python3; else P=python3; fi
exec $P "${MUSE_BRIDGE_HOME:-$HOME/.local/share/muse-cli-bridge}/muse_mac.py" "$@"
