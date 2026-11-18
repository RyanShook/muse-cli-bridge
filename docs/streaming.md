# Streaming: real token streaming for Muse in your terminal

> Unofficial community project. Not affiliated with, endorsed by, or supported by Meta.

`muse-cli send --wait` polls chat history and returns only the completed reply, which would make every harness wait for one lump of text. The gateway itself streams, so the bridge streams too.

## How it works

- `harness/muse_stream.py` runs one streaming turn. It must run under the muse-cli install's Python (the interpreter that has the `muse_cli` package); the shim discovers it by resolving the `muse-cli` symlink, with the conventional pipx path as fallback. Override with `MUSE_STREAM_CMD`.
- It subscribes to the gateway's `chat.subscribe` delta events for the thread **before** sending, opens the send on the same connection, adopts the first genuine reply message, and emits NDJSON on stdout: `baseline`, `sent`, `start`, `delta` (one per text append), `final`, or `error`.
- The shim forwards each `delta` as its own SSE chunk the moment it lands. Assembled deltas matched the canonical history final byte for byte in live testing.
- A reply that is a tool call is never streamed as text: a classifier buffers anything that could be the start of the `muse-tool` fence, and tool calls are delivered atomically at completion in the standard `tool_calls` shape.
- If the delta stream stalls or dies, the helper falls back to polling chat history on a second connection, using muse-cli's own reply rules.
- Non-streaming requests keep the plain `send --wait` path.

Exit codes for the helper: 0 final reply, 2 auth/import failure, 3 gateway failure, 4 timeout. The helper never reads or prints cookie values; authentication happens entirely inside muse_cli's connect, exactly as with the CLI itself.
