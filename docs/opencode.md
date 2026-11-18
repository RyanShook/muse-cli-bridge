# How to use Muse in OpenCode

> Unofficial community project. Not affiliated with, endorsed by, or supported by Meta.

OpenCode attached directly to the bridge in live trials (OpenCode 2.3.0, ranked first of the tested harnesses) through its native OpenAI-compatible provider config. No bridge code inside OpenCode, no OpenCode account.

## Setup with the launcher (recommended)

```bash
./install.sh        # from the muse-cli-bridge checkout, once
opencode-muse                       # interactive TUI
opencode-muse run "summarise this project"
opencode-muse run --auto "..."      # one-shot, auto-approve tools
```

The launcher (`harness/opencode-muse.sh`):

1. Auto-starts the shim on port 8787 if `http://127.0.0.1:8787/v1/models` is not answering.
2. Runs OpenCode with an isolated XDG home under `~/.local/share/muse-opencode`, so your real `~/.config/opencode` is never loaded or modified.
3. Writes this provider config on first run (`config/opencode/opencode.jsonc` in the isolated home):

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "model": "muse-shim/muse-personal",
  "providers": {
    "muse-shim": {
      "name": "Muse Shim",
      "env": ["MUSE_SHIM_API_KEY"],
      "package": "@opencode/ai/providers/openai-compatible",
      "settings": { "baseURL": "http://127.0.0.1:8787/v1" },
      "models": {
        "muse-personal": {
          "name": "Personal Muse",
          "capabilities": { "tools": true, "input": ["text"], "output": ["text"] },
          "limit": { "context": 200000, "output": 32000 }
        }
      }
    }
  }
}
```

4. Sets `MUSE_SHIM_API_KEY=dummy` (the shim ignores the key) and execs `opencode --standalone`, so each invocation uses a private server instead of OpenCode's background service. For scripted use, redirect stdin from /dev/null; OpenCode reads a non-TTY stdin as extra prompt context.

## Manual setup

Add the same provider block to your own OpenCode config, set `MUSE_SHIM_API_KEY=dummy`, start the shim (`muse-shim`), and select model `muse-shim/muse-personal`.

## Verification

1. Plain reply: send `Reply with exactly HELLO`. Expected: `HELLO`.
2. Tool call: in a scratch project with a `notes.txt` containing `BRIDGE-TEST-1234`, ask the agent to find the file containing that string and report its contents. Expected: OpenCode runs a shell/grep tool and the agent names `notes.txt` and its contents.
3. Resume: `opencode-muse run --session <id> "..."` continues a session; list sessions with `opencode session list` in the isolated environment.

Known quirk: OpenCode generates a session title concurrently with the first turn; on the bridge's single-lane thread a trivial first reply can occasionally show the title text instead. Re-send the prompt; tool work was not affected in trials.
