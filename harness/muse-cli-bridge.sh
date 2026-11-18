#!/bin/sh
# muse-cli-bridge — dispatcher for the installed bridge.
#
#   muse-cli-bridge            # default harness: OpenCode wired to Muse
#   muse-cli-bridge auth       # one-time muse-cli install + auth + status
#   muse-cli-bridge shim ...   # run the OpenAI-compatible shim in foreground
#   muse-cli-bridge run "..."  # one-shot through OpenCode (passed through)
set -e
SHARE="${MUSE_BRIDGE_HOME:-$HOME/.local/share/muse-cli-bridge}"
case "${1:-}" in
  auth|setup)
    shift
    exec python3 "$SHARE/muse_auth.py" "$@"
    ;;
  shim)
    shift
    exec python3 "$SHARE/muse_shim.py" "$@"
    ;;
  *)
    exec opencode-muse "$@"
    ;;
esac
