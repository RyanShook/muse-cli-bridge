#!/bin/zsh
# opencode-muse — run OpenCode (unmodified) against your personal Muse
# agent through the local muse-shim (OpenAI-compatible, port 8787).
#
# Isolation: OpenCode runs with its own XDG home under
# ~/.local/share/muse-opencode, so your real ~/.config/opencode is never loaded or modified, and no OpenCode account is involved: the
# provider key is a dummy, the only real auth is muse-cli's, inside the shim.
# The native OpenCode v2 config declares a custom OpenAI-compatible provider
# (@opencode/ai/providers/openai-compatible) pointing at the shim: direct
# attach to the shim, no extra adapter. --standalone gives each invocation
# a private server so the isolated environment is always the one in force.
#
# Usage:
#   opencode-muse                      # interactive TUI
#   opencode-muse run "do the thing"   # one-shot
#   opencode-muse run --auto "..."     # one-shot, auto-approve tools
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

ROOT="$HOME/.local/share/muse-opencode"
CFG="$ROOT/config/opencode/opencode.jsonc"
mkdir -p "$ROOT/config/opencode" "$ROOT/data" "$ROOT/cache" "$ROOT/state"
if [ ! -f "$CFG" ]; then
  cat > "$CFG" <<'JSON'
{
  "$schema": "https://opencode.ai/config.json",
  "model": "muse-shim/muse-personal",
  "command": {
    "effort": {
      "template": "/effort $ARGUMENTS",
      "description": "Set the prompt-text effort level: low, medium, high, or max"
    }
  },
  "providers": {
    "muse-shim": {
      "name": "Muse Shim",
      "env": ["MUSE_SHIM_API_KEY"],
      "package": "@opencode/ai/providers/openai-compatible",
      "settings": { "baseURL": "http://127.0.0.1:8787/v1" },
      "models": {
        "muse-personal": {
          "name": "Personal Muse",
          "capabilities": {
            "tools": true,
            "input": ["text"],
            "output": ["text"],
            "reasoning": { "supported": false }
          },
          "limit": { "context": 200000, "output": 32000 }
        }
      }
    }
  }
}
JSON
fi

# Older installs wrote the config before the /effort command existed;
# merge the command into an existing config that lacks it (the file this
# launcher writes is plain JSON). The shim intercepts the expanded
# "/effort ..." user message and answers it locally.
if [ -f "$CFG" ] && ! grep -q '"effort"' "$CFG"; then
  python3 - "$CFG" <<'PYEOF' || true
import json, sys
try:
    cfg = json.load(open(sys.argv[1]))
    cfg.setdefault("command", {})["effort"] = {
        "template": "/effort $ARGUMENTS",
        "description": "Set the prompt-text effort level: low, medium, high, or max",
    }
    json.dump(cfg, open(sys.argv[1], "w"), indent=2)
except Exception:
    pass
PYEOF
fi

export XDG_CONFIG_HOME="$ROOT/config"
export XDG_DATA_HOME="$ROOT/data"
export XDG_CACHE_HOME="$ROOT/cache"
export XDG_STATE_HOME="$ROOT/state"
export MUSE_SHIM_API_KEY=dummy
export OPENCODE_DISABLE_FREE_MODELS=1

# --model is a run-command flag, not a root flag; the TUI takes the default
# model from the config above.
if [ "${1:-}" = "run" ]; then
  shift
  exec opencode --standalone run --model muse-shim/muse-personal "$@"
fi
exec opencode --standalone "$@"
