# How to use Muse with Goose

> Unofficial community project. Not affiliated with, endorsed by, or supported by Meta.

Goose attached directly to the bridge in live trials (Goose 1.59.0) through its built-in OpenAI provider, configured purely by environment variables. Goose runs the tools locally; Muse is the model.

## Setup with the launcher (recommended)

```bash
./install.sh        # from the muse-cli-bridge checkout, once
goose-muse
```

The launcher (`harness/goose-muse.sh`) auto-starts the shim on port 8787 if needed, then exports:

```bash
export GOOSE_PROVIDER=openai
export GOOSE_MODEL=muse-personal
export OPENAI_API_KEY=dummy
export OPENAI_HOST=http://127.0.0.1:8787
export OPENAI_BASE_PATH=v1/chat/completions
exec goose "$@"
```

## Manual setup

Start the shim (`muse-shim`), export the same five variables in your shell, and run `goose`.

## Verification

1. Plain reply: send `Reply with exactly HELLO`. Expected: `HELLO`.
2. Tool call: in a scratch project with a `notes.txt` containing `BRIDGE-TEST-1234`, ask Goose to find the file containing that string and report its contents. Expected: Goose executes a shell tool and the agent names `notes.txt` and its contents.
3. Sessions: Goose keeps its own sessions; resuming a Goose session continues in the same shared Muse thread on the bridge side.
