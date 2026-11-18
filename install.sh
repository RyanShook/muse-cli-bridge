#!/bin/sh
# install.sh — install muse-cli-bridge for the current user.
#
# Copies the bridge code to ~/.local/share/muse-cli-bridge and the
# launchers to ~/.local/bin:
#   muse-cli-bridge        dispatcher (default: OpenCode; also auth/repl/shim)
#   muse-shim              the OpenAI-compatible shim, foreground
#   opencode-muse          OpenCode wired to Muse through the shim
#   goose-muse             Goose wired to Muse through the shim
#   pi-muse                Pi wired to Muse through the shim
#   aider-muse             Aider wired to Muse through the shim
#   muse-cli-bridge-repl   the bespoke terminal REPL
#
# It does NOT install muse-cli and does NOT touch any login or cookie.
# Do that first (README, "Install"): install muse-cli, log in at muse.ai
# in your browser, run `muse-cli auth export`, verify `muse-cli status`.
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
SHARE="${MUSE_BRIDGE_HOME:-$HOME/.local/share/muse-cli-bridge}"
BIN="$HOME/.local/bin"
STATE="$HOME/.local/state/muse-cli-bridge"

mkdir -p "$SHARE" "$BIN" "$STATE"
cp "$SRC/harness/muse_shim.py" "$SRC/harness/muse_stream.py" \
   "$SRC/harness/muse_mac.py" "$SRC/harness/config.example.json" "$SHARE/"

for pair in \
  "muse-cli-bridge.sh:muse-cli-bridge" \
  "muse-shim.sh:muse-shim" \
  "opencode-muse.sh:opencode-muse" \
  "goose-muse.sh:goose-muse" \
  "pi-muse.sh:pi-muse" \
  "aider-muse.sh:aider-muse" \
  "muse-cli-bridge-repl.sh:muse-cli-bridge-repl"
do
  src="${pair%%:*}"; dst="${pair##*:}"
  cp "$SRC/harness/$src" "$BIN/$dst"
  chmod +x "$BIN/$dst"
done
chmod +x "$SHARE/muse_shim.py" "$SHARE/muse_stream.py" "$SHARE/muse_mac.py"

echo "Installed muse-cli-bridge code to $SHARE"
echo "Installed launchers to $BIN (make sure $BIN is on your PATH)"
echo
echo "Next steps:"
echo "  1. muse-cli status            # transport installed and logged in"
echo "  2. muse-shim                  # start the bridge (foreground), or"
echo "     opencode-muse              # start a harness (auto-starts the bridge)"
echo "  3. curl http://127.0.0.1:8787/v1/models   # confirm the bridge is listening"
