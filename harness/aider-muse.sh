#!/bin/zsh
# aider-muse — run Aider (unmodified) against your personal Muse agent
# through the local muse-shim (port 8787), via LiteLLM's OpenAI-compatible
# route: OPENAI_API_BASE + OPENAI_API_KEY (dummy) and an "openai/<model>"
# model name. No Aider account, no config file written: everything is env.
#
# Aider is a pair-programming editor, not a tool-loop harness: it reasons
# over the files you add to the chat plus its repo map. It cannot search a
# directory on its own. Analytics and auto-commits are off.
#
# Usage:
#   aider-muse file1.py file2.py        # interactive session on those files
#   aider-muse --chat-mode ask file.py  # read-only Q&A over added files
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

export OPENAI_API_BASE="$BASE/v1"
export OPENAI_API_KEY=dummy

exec aider --model openai/muse-personal \
  --no-auto-commits --no-analytics --no-show-model-warnings "$@"
