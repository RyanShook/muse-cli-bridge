#!/bin/sh
# goose-muse: Goose (local tools on this Mac) with your personal Muse as
# the model, through muse-shim on localhost. Starts the shim if needed.
# Working config proven 2026-11-13 (see docs/goose.md).
# Install: copy to ~/.local/bin/goose-muse and chmod +x.
if ! curl -s --max-time 2 http://127.0.0.1:8787/v1/models >/dev/null 2>&1; then
  mkdir -p ~/.local/state/muse-cli-bridge
  nohup muse-shim --port 8787 >> ~/.local/state/muse-cli-bridge/shim.log 2>&1 &
  sleep 2
fi
export GOOSE_PROVIDER=openai
export GOOSE_MODEL=muse-personal
export OPENAI_API_KEY=dummy
export OPENAI_HOST=http://127.0.0.1:8787
export OPENAI_BASE_PATH=v1/chat/completions
exec goose "$@"
