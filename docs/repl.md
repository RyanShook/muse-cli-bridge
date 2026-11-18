# The built-in terminal REPL: use Muse in your terminal, no harness needed

> Unofficial community project. Not affiliated with, endorsed by, or supported by Meta.

`harness/muse_mac.py` is a bespoke terminal harness around muse-cli, shipped in this repo. It predates the shim launchers and still works: it opens one persistent Muse side chat, sends a compact context packet (host, OS, working directory, local time, tool protocol), and runs a prompt-mediated local tool loop.

## Setup

```bash
./install.sh        # from the muse-cli-bridge checkout, once
muse-cli-bridge auth          # one-time: muse-cli install check + auth export + status
muse-cli-bridge-repl          # interactive REPL in the current directory
muse-cli-bridge-repl "what is in this directory?"   # one-shot
muse-cli-bridge-repl --dry-run "hello"              # exercise the tool loop locally, no login
```

## Tools and permission gates

The agent calls tools by replying with one fenced `muse-tool` JSON block. Available tools: `bash`, `read_file`, `write_file`, `edit`, `list_dir`, `glob`, `grep`, `sysinfo`, `ps`. Every tool runs in the session's working directory (the path jail); a path outside the jail needs an explicit approval naming the path. Permission modes, from `~/.config/muse-cli-bridge/config.json`:

- `readonly`: read-only tools only, gated tools denied.
- `approve` (default): gated tools (bash, writes, edits) ask y/n per call; allowlist patterns and per-session grants can pre-approve.
- `yolo`: everything allowed. Use with care.

## In-session commands

- `/threads`: list Muse side chats, current one marked.
- `/switch <id-or-name>`: move this terminal session to another side chat (the context packet is re-sent).
- `/new [title]`: start a new side chat.
- `/main`: switch to your main Muse chat (asks for confirmation first).
- `/effort low|medium|high|max`: set the prompt-text effort level (shared with the shim via `~/.local/state/muse-cli-bridge/effort.json`).

## Context files and transcripts

- User context: `~/.config/muse-cli-bridge/MUSE-CLI-BRIDGE.md`
- Project context: `./.muse-cli-bridge.md` in the working directory
- Transcripts: JSONL under `~/.local/state/muse-cli-bridge/sessions/`; reopen one with `muse-cli-bridge-repl --resume`.
- The REPL and the shim share one thread store (`~/.local/state/muse-cli-bridge/thread.json`), so both land in the same Muse side chat, titled `Terminal (muse-cli-bridge)`.
