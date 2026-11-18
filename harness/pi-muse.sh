#!/bin/zsh
# pi-muse — run Pi (the Pi coding agent, unmodified) against your
# personal Muse agent through the local muse-shim (port 8787).
#
# Isolation: PI_CODING_AGENT_DIR points at ~/.local/share/muse-pi/agent, so
# your real ~/.pi is never read or written by these sessions. The custom
# provider lives in that directory's models.json (written on first run):
# an OpenAI-compatible provider ("openai-completions") pointing at the shim
# with a dummy key; the only real auth is muse-cli's, inside the shim.
# Direct attach to the shim, no extra adapter.
#
# Usage:
#   pi-muse                 # interactive TUI
#   pi-muse -p "prompt"     # one-shot print mode
set -e
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

PORT=8787
BASE="http://127.0.0.1:$PORT"

# Start the shim if it is not already answering.
if ! curl -s -m 2 "$BASE/v1/models" >/dev/null 2>&1; then
  mkdir -p "$HOME/.local/state/muse-cli-bridge"
  nohup python3 "${MUSE_BRIDGE_HOME:-$HOME/.local/share/muse-cli-bridge}/muse_shim.py" --port $PORT \
    >>"$HOME/.local/state/muse-cli-bridge/shim.log" 2>&1 &
  for i in {1..20}; do
    curl -s -m 2 "$BASE/v1/models" >/dev/null 2>&1 && break
    sleep 0.5
  done
fi

AGENT_DIR="$HOME/.local/share/muse-pi/agent"
mkdir -p "$AGENT_DIR"
if [ ! -f "$AGENT_DIR/models.json" ]; then
  cat > "$AGENT_DIR/models.json" <<'JSON'
{
  "providers": {
    "muse-shim": {
      "baseUrl": "http://127.0.0.1:8787/v1",
      "apiKey": "dummy",
      "api": "openai-completions",
      "models": [
        {
          "id": "muse-personal",
          "name": "Personal Muse (muse-shim)",
          "reasoning": false,
          "input": ["text"],
          "cost": { "input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0 },
          "contextWindow": 200000,
          "maxTokens": 32000
        }
      ]
    }
  }
}
JSON
fi

export PI_CODING_AGENT_DIR="$AGENT_DIR"
exec pi --provider muse-shim --model muse-personal "$@"
