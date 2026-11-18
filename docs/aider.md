# How to use Muse with Aider

> Unofficial community project. Not affiliated with, endorsed by, or supported by Meta.

Aider attached directly to the bridge in live trials (Aider 0.86.2) through LiteLLM's OpenAI-compatible route: environment variables only, no config file. Its launcher was proven against the production bridge. Aider is supported; it was ranked below the tool-loop harnesses on fit, not compatibility.

Know Aider's class before you start: Aider is a pair-programming editor, not an autonomous tool-loop harness. It reasons over the files you add to the chat plus its repo map. It cannot search a directory on its own, and its resume story is per-directory chat history files (`.aider.chat.history.md`), not sessions.

## Setup with the launcher (recommended)

```bash
./install.sh        # from the muse-cli-bridge checkout, once
cd your-project
aider-muse path/to/file1.py path/to/file2.py        # interactive session on those files
aider-muse --chat-mode ask path/to/file.py          # read-only Q&A over added files
```

The launcher (`harness/aider-muse.sh`) auto-starts the shim on port 8787 if needed, then exports and runs:

```bash
export OPENAI_API_BASE=http://127.0.0.1:8787/v1
export OPENAI_API_KEY=dummy
aider --model openai/muse-personal \
  --no-auto-commits --no-analytics --no-show-model-warnings
```

No Aider account is involved and no Aider config file is written; the only real auth is muse-cli's, inside the shim.

## Verification

1. Plain reply: send `Reply with exactly HELLO`. Expected: the reply text is exactly `HELLO` (Aider prints its banner around replies; that is normal).
2. Inspection test: add three small files to the chat, one of them containing `BRIDGE-TEST-1234`, then in ask mode ask which file contains the string and what its full contents are. Expected: the correct file and contents. (Add the files explicitly; Aider will not go looking for them.)
3. If a run returns an empty response, simply rerun it; that flake was seen once in trials and passed on rerun.
