#!/bin/sh
# muse-cli-bridge-repl — the bespoke muse_mac.py terminal harness
# (prompt-mediated tool loop, permission gates, JSONL transcripts,
# /threads /switch /new commands).
#
# The REPL talks to the same single shared thread in
# ~/.local/state/muse-cli-bridge/thread.json that muse-shim uses, so REPL
# and harness sessions all reach the same personal Muse agent thread.
# (For the default OpenCode entry point, see harness/muse-cli-bridge.sh.)
# Install: copy to ~/.local/bin/muse-cli-bridge-repl and chmod +x.
if [ -x /opt/homebrew/bin/python3 ]; then P=/opt/homebrew/bin/python3; else P=python3; fi
exec $P "${MUSE_BRIDGE_HOME:-$HOME/.local/share/muse-cli-bridge}/muse_mac.py" "$@"
