# How muse-cli-bridge works

> Unofficial community project. Not affiliated with, endorsed by, or supported by Meta. Not an official Muse API or CLI; built on the unofficial, reverse-engineered muse-cli transport, whose unversioned internal interfaces may break.

## The point: an agent, not a pipe

A model API is a pipe to a model: stateless, no memory of you, no tools unless you build them. This stack is built the other way around. The thinking end is your personal Muse agent, the same agent you talk to at muse.ai, replying in a real Muse thread with the memory and personal context it brings to your Muse chats. The working end is a harness on your own computer, which lends that agent its local tools (shell, files, search, processes) and runs them locally, under your permission gates. The bridge in the middle only translates between the two; what you end up with is your Muse assistant, with its context, doing real work on your machine from your CLI.

## The stack

1. **Harness** (OpenCode, Goose, Pi, Aider, or the built-in REPL) runs locally and owns the tools: shell, files, editors, executed on your computer under the harness's (or the REPL's) permission gates. It thinks it is talking to an OpenAI-compatible model endpoint.
2. **muse-shim** (`harness/muse_shim.py`) is a standard-library Python HTTP server on `127.0.0.1:8787` exposing `GET /v1/models` and `POST /v1/chat/completions` for the single model `muse-personal`.
3. **muse-cli** is the transport: the shim runs `muse-cli send --wait --thread <id>` for non-streaming turns, and `harness/muse_stream.py` (which imports the muse_cli package) for streaming turns.
4. **Your personal Muse agent** receives the turn as a message in one persistent side chat on muse.ai and replies in that chat.

## One thread for the whole terminal stack

All shim clients and the REPL share a single Muse side chat. Its id lives in `~/.local/state/muse-cli-bridge/thread.json`. Rules:

- On startup and before the first send, the stored thread is verified (`muse-cli threads`, plus a history probe so archived threads count as existing).
- If it is provably gone, exactly one new thread is created, its id saved, the protocol/context packet re-sent, and the turn continues. The bridge never fails a run because the thread was deleted, and never creates a second thread while a live stored one exists.
- Clients resend their full local history on every request. While the history extends what was already sent, only the new tail is forwarded. When it does not extend it (new local conversation, compaction, rewrite), only the newest user/tool messages are sent, prefixed with a short reset note, into the same thread.

## Prompt-mediated tool calls

There is no native function-calling channel through muse-cli, so the shim renders the harness's tool schemas into a compact prime (tool name, argument names and types, one-line description) and instructs the agent to answer either in plain text or with one fenced `muse-tool` block. The shim parses that block with a real JSON decoder and returns it as an OpenAI `tool_calls` response; the harness executes the tool; the result is rendered back, capped at 8,000 characters.

## Lean payload levers

- Compact tool prime, sent once per thread per tool set, instead of full JSON schemas per turn.
- Client system/developer prompts (tens of KB of harness boilerplate) are replaced by a one-line omission note; user messages go through intact.
- A tool-less turn with a single short user message is forwarded as just that message.
- Session-title calls from the harness are answered locally from the user's own first message, at zero agent turns.
- `/effort low|medium|high|max` appends effort instruction text to prompts; the command itself is intercepted and answered locally.

## Limits that are part of the design

- **Single lane.** One shared thread means one active harness at a time; concurrent clients can cross replies.
- **Chat-paced latency.** Every turn is a real chat turn with the agent's full server-side context, which no client payload change can strip.
- **Zero usage numbers.** The transport exposes no token counts, so completions report usage as zeros.
- **Unofficial transport.** muse-cli speaks reverse-engineered, unversioned muse.ai gateway interfaces (HTTPS auth with your browser cookie, then an encrypted Noise-XX WebSocket). They can change without notice.
