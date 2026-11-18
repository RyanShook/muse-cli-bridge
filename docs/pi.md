# How to use Muse in Pi

> Unofficial community project. Not affiliated with, endorsed by, or supported by Meta.

Pi attached directly to the bridge in live trials (Pi 0.73.1, `@mariozechner/pi-coding-agent`), ranked second of the tested harnesses and the cleanest trial: leanest payloads, no concurrent title calls. Note: the `@mariozechner/pi-*` package line is deprecated in favour of the successor `@earendil-works/pi-coding-agent` from the same project ([earendil-works/pi](https://github.com/earendil-works/pi), formerly badlogic/pi-mono); the config format below is the trialed one, and continuity on the successor line was not reverified in the trials.

## Setup with the launcher (recommended)

```bash
./install.sh        # from the muse-cli-bridge checkout, once
pi-muse                       # interactive TUI
pi-muse -p "explain this repository"   # one-shot print mode
pi-muse -p --continue "..."   # continue the latest session in this directory
```

The launcher (`harness/pi-muse.sh`):

1. Auto-starts the shim on port 8787 if needed.
2. Points `PI_CODING_AGENT_DIR` at an isolated agent dir under `~/.local/share/muse-pi/agent`, so your real `~/.pi` is never read or written.
3. Writes this `models.json` there on first run:

```json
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
```

4. Execs `pi --provider muse-shim --model muse-personal`.

## Verification

1. `pi-muse --list-models` (or Pi's model list in the TUI) shows `muse-personal` before you run anything.
2. Plain reply: send `Reply with exactly HELLO`. Expected: `HELLO`.
3. Tool call: in a scratch project with a `notes.txt` containing `BRIDGE-TEST-1234`, ask Pi to find the file containing that string. Expected: one `bash` tool call, then the correct file and contents.
