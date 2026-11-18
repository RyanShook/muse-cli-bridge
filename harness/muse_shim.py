#!/usr/bin/env python3
"""muse-shim: localhost OpenAI-compatible endpoint in front of muse-cli.

Purpose : most open-source harnesses accept
a custom OpenAI-compatible endpoint with zero code changes. This shim lets
a harness run UNMODIFIED against your personal Muse agent (tested end to
end with OpenCode, Goose, Pi, and Aider; other OpenAI-compatible clients,
for example Hermes, Cline, Continue, and smolagents, are in the same class
and should work the same way):

    harness --(POST /v1/chat/completions)--> muse-shim (this file, localhost)
      --(muse-cli send --wait --thread <the one shim thread>)--> personal Muse

Translation: incoming messages + OpenAI tool schemas are rendered into the
muse-cli-bridge prompt protocol (the agent is taught to answer either in plain text
or with ONE fenced ```muse-tool block whose "tool" is one of the caller's
function names); a fenced reply is parsed back into an OpenAI `tool_calls`
response, plain text into a normal assistant message. Usage is reported
as zeros (the transport exposes no token counts).

Streaming (docs/streaming.md): `stream: true` is REAL streaming. The turn runs
through muse_stream.py, which subscribes to the gateway's delta events for
the thread and forwards each text chunk as its own SSE chunk the moment
it lands. A reply that is a muse-tool call is never streamed as text: the
classifier buffers anything that could be the fence and tool calls are
delivered atomically at completion, in the same two-chunk shape this
shim always used. Non-streaming requests keep the `send --wait` path.

Lean payloads (also docs/streaming.md): the shim forwards as little as it can.
(a) The protocol prime carries a COMPACT tool summary (name, arg
names/types, one-line description), not the client's full JSON schemas,
and is sent once per thread per tool set, not per turn. (b) Client
system/developer prompts (tens of KB of harness boilerplate) are replaced
by a one-line omission note; the user's messages, which already carry
cwd and timestamps, go through intact. (c) A tool-less turn consisting of
a single short user message is forwarded as just that message (no reset
note, no role prefix). (d) Client session-title calls are answered locally from the user's own
words and never reach the agent thread at all (disable with
MUSE_SHIM_LOCAL_TITLE=0). Two shapes are detected: Goose's system
"Generate a short title..." and OpenCode's user-message shape ("Here is
the first message of the conversation: ... Reply with only the title."),
the latter only recognized since a later fix (before that, every
OpenCode session burned a real agent turn on titling).
(e) Oversized tool RESULT payloads are capped at 8,000 chars when
forwarded (with a "[truncated N chars]" note), so a giant file dump
does not ride every subsequent turn. (f) The protocol prime instructs
the agent to answer tersely (headline style, no restating context, no
narrating tool use) so reply payloads stay light too. The stripping in
(b) and the title interception in (d) are client-agnostic: they apply
to every client's system/developer messages and session-title calls,
OpenCode's included, not just Goose's.

Prompt-text effort control (/effort): the level is appended as
instruction text inside the prompt, and that text materially changes
the depth and care of the reply; there is no separate API effort
parameter through this transport. When the newest user message is an
`/effort <level>` command (low, medium, high, max; `/effort` or
`/effort status` reports the current level), the shim stores the level
in ~/.local/state/muse-cli-bridge/effort.json, answers LOCALLY (no agent
turn, no chat traffic), and appends the level's text to the end of
every send until changed. Default: no append. muse-cli-bridge-repl writes
the same effort.json with its own local /effort command.
What the shim cannot do: the Muse runtime wraps every side-chat turn in
its own standing context (memory, goals, instructions) on the VM side;
no client payload change can strip that, and none is claimed to.

Thread mapping: ONE persistent muse-cli thread for the WHOLE TERMINAL
STACK, shared by every client of this shim AND by muse-cli-bridge itself. Its id
lives in the single shared store, ~/.local/state/muse-cli-bridge/thread.json,
which muse-cli-bridge reads and writes too; whichever harness resolves the thread
first wins, and the other adopts the same id. The thread's title is
"Terminal (muse-cli-bridge)". (The shim's old private store, shim-thread.json,
is retired: it is deleted on first resolution and never consulted again.
Before that, two harnesses each owning a thread is why users kept seeing
two terminal side chats, and before THAT the shim mapped one thread per
session key and started a fresh thread whenever a client's history did
not extend the previous one; a single Goose trial spawned nine
"Terminal (muse-cli-bridge)" side chats that way.)

ALWAYS RECREATE (standing rule): on every startup and
before the first send, verify the stored dedicated thread still exists
(muse-cli threads, with a muse-cli history probe for archived threads); if
it is missing, deleted, or its send fails as not-found, create exactly one
new thread with the standard title, persist its id to the shared store,
resend the context/protocol packet, and continue. If the shared store was
meanwhile updated by muse-cli-bridge to a different live thread, adopt that one
instead of creating. Never create a second thread while a live stored one
exists, and never fail a run because the thread was deleted.

History handling: clients resend their full local history on every request.
While a history extends what was already sent, only the new tail is sent.
When it does NOT extend it (a new local conversation, a compaction, any
rewrite), the shim does NOT start a new thread and does NOT resend the whole
history: it sends only the newest user/tool-result message(s) as the next
turn in the same thread, prefixed with a short note
("[new local conversation in the same terminal thread]") so the agent knows
the local context reset.

A new thread is created ONLY when no live stored thread exists (none
recorded yet, or the recorded one was deleted: see ALWAYS RECREATE
above). The former escape hatches (env MUSE_SHIM_NEW_THREAD=1, header
`X-Muse-New-Thread: 1`) are REMOVED under the one-chat rule: there is exactly one terminal side chat, full stop.
The `X-Muse-Session` header still keys per-client delta/priming state, but
it no longer selects a thread: every key lands in the same thread.

Localhost only by default (binds 127.0.0.1). Stdlib only.
"""
import argparse, hashlib, json, os, pathlib, re, shlex, shutil, subprocess, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAC_STATE = pathlib.Path.home() / ".local" / "state" / "muse-cli-bridge"
THREAD_FILE = MAC_STATE / "thread.json"  # THE shared store (muse-cli-bridge uses it too)
LEGACY_SHIM_THREAD_FILE = MAC_STATE / "shim-thread.json"  # retired; deleted, never read
CHAT_TITLE = "Terminal (muse-cli-bridge)"
MODEL_ID = "muse-personal"
WAIT_DEFAULT = 300
NOT_FOUND_MARKERS = ("not_found", "session not found", "status=404")
RESET_NOTE = "[new local conversation in the same terminal thread]"
TITLE_SYSTEM_MARKER = "Generate a short title"
LEAN_MAX_CHARS = 600
TOOL_RESULT_CAP = 8000  # chars; past this a forwarded tool result is truncated

# ------------------------------------------------- prompt-text effort control
# /effort: the level is appended as instruction text inside the prompt,
# and that text materially changes the depth and care of the reply;
# there is no separate API effort parameter through this transport.
EFFORT_FILE = MAC_STATE / "effort.json"
EFFORT_APPENDS = {
    "low": "[effort: low] Answer fast and briefly. Minimal reasoning, no extras.",
    "medium": "[effort: medium] Reason normally, keep it tight.",
    "high": "[effort: high] Think deeply and thoroughly before answering. Check your work.",
    "max": ("[effort: max] Maximum depth: exhaustive reasoning, verify every step, "
            "consider alternatives before answering.\n"
            "[turbo] Full pace: pursue every angle in parallel, heavy effort, "
            "no economizing; be as fast as the depth allows."),
}

def load_effort():
    """The stored effort level, or None (default: no append)."""
    try:
        if EFFORT_FILE.is_file():
            lvl = json.loads(EFFORT_FILE.read_text()).get("level")
            if lvl in EFFORT_APPENDS:
                return lvl
    except Exception:
        pass
    return None

def save_effort(level):
    try:
        MAC_STATE.mkdir(parents=True, exist_ok=True)
        EFFORT_FILE.write_text(json.dumps({"level": level}) + "\n")
    except Exception:
        pass

def effort_append():
    lvl = load_effort()
    return EFFORT_APPENDS[lvl] if lvl else None

def detect_effort_command(messages):
    """If the newest user message is an /effort command, handle it
    locally and return the reply text; otherwise return None. Local
    handling means zero agent turns and zero chat traffic."""
    text = ""
    for m in reversed(messages or []):
        if m.get("role") == "user":
            text = _message_text(m).strip()
            break
    if not (text == "/effort" or text.startswith("/effort ") or text.startswith("/effort\t")):
        return None
    arg = text[len("/effort"):].strip().lower()
    if arg in ("", "status"):
        cur = load_effort()
        return f"Effort: {cur}." if cur else "Effort: off (no effort text is appended)."
    if arg in EFFORT_APPENDS:
        save_effort(arg)
        return (f"Effort set to {arg}. The {arg} effort text will be appended "
                "to your prompts until changed.")
    return "Invalid effort level. Use one of: low, medium, high, max (or /effort status)."
TITLE_STOPWORDS = {"a", "an", "the", "with", "for", "and", "or", "to", "of",
                   "in", "on", "is", "it", "me", "my", "please"}

_lock = threading.Lock()
_sessions = {}  # key -> {"tools_hash": str, "primed_thread": str|None, "history": [rendered,...]}
_thread_id = None        # the one shim thread (in-memory)
_thread_loaded = False   # stored thread has been read/validated in this process
_thread_origin = None    # "stored" | "created" (how _thread_id was obtained)

class ThreadGoneError(RuntimeError):
    """The stored thread was deleted server-side (gateway not_found)."""

def find_muse_cli():
    return shutil.which("muse-cli") or str(pathlib.Path.home() / ".local" / "bin" / "muse-cli")

def _cli_json(argv, timeout):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"muse-cli {argv[1]} failed ({r.returncode}): {(r.stderr or r.stdout)[:600]}")
    return json.loads(r.stdout)

def _looks_not_found(text):
    low = str(text).lower()
    return any(m in low for m in NOT_FOUND_MARKERS)

# ---------------------------------------------------------------- thread

def _save_thread(tid):
    try:
        MAC_STATE.mkdir(parents=True, exist_ok=True)
        THREAD_FILE.write_text(json.dumps(
            {"thread_id": tid, "title": CHAT_TITLE}) + "\n")
    except Exception:
        pass

def _load_stored_thread():
    """The shared store only. The retired shim-thread.json is never read:
    two stores naming two threads is exactly the bug being removed."""
    try:
        if THREAD_FILE.is_file():
            return json.loads(THREAD_FILE.read_text()).get("thread_id")
    except Exception:
        pass
    return None

def _retire_legacy_store():
    """Delete the retired shim-thread.json once the shared store rules.
    Best effort; a leftover file is inert because nothing reads it."""
    try:
        if LEGACY_SHIM_THREAD_FILE.is_file():
            LEGACY_SHIM_THREAD_FILE.unlink()
    except Exception:
        pass

def _thread_exists(tid):
    """True unless the thread is provably gone. A live check via
    `muse-cli threads` (active list) plus a `muse-cli history` probe
    (archived threads still exist and must not be duplicated). Any
    inconclusive failure counts as existing: never create a second thread
    on a guess."""
    cli = find_muse_cli()
    try:
        rows = _cli_json([cli, "threads"], 60)
        if isinstance(rows, list) and any(r.get("session_id") == tid for r in rows):
            return True
    except Exception:
        pass
    try:
        r = subprocess.run([cli, "history", "--thread", tid, "--limit", "1"],
                           capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return True
        if _looks_not_found((r.stderr or "") + (r.stdout or "")):
            return False
    except Exception:
        pass
    return True

def _create_thread():
    cli = find_muse_cli()
    out = _cli_json([cli, "session-start", "--title", CHAT_TITLE], 60)
    tid = out.get("session_id") or out.get("id")
    if not tid:
        raise RuntimeError(f"session-start returned no id: {str(out)[:300]}")
    _save_thread(tid)
    return tid

def ensure_thread():
    """Return the one shared terminal thread, creating it only when no
    live stored thread exists (ALWAYS RECREATE). Startup consistency:
    the resolved id is (re)written to the shared store, so a stale store
    is repaired from the live thread, never the other way round."""
    global _thread_id, _thread_loaded, _thread_origin
    with _lock:
        if _thread_id:
            return _thread_id
        if not _thread_loaded:
            _thread_loaded = True
            stored = _load_stored_thread()
            if stored and _thread_exists(stored):
                _thread_id = stored
                _thread_origin = "stored"
                _retire_legacy_store()
                return _thread_id
            if stored:
                sys.stderr.write(f"[muse-shim] stored thread {stored} no longer exists; "
                                 "recreating it (ALWAYS RECREATE rule)\n")
            _thread_id = _create_thread()
            _thread_origin = "created"
            _retire_legacy_store()
            return _thread_id
    return _thread_id

def _recreate_thread():
    """Self-heal after a send failed as not-found. First re-read the
    shared store: muse-cli-bridge may already have recreated the thread and
    updated the store, in which case adopt its id (the two harnesses
    must never hold different ids). Only when the store still names the
    dead thread (or nothing live) create exactly one fresh one and
    persist it. Session delta state is kept; the caller resends the
    protocol prime with the retried turn."""
    global _thread_id, _thread_loaded, _thread_origin
    with _lock:
        old = _thread_id
        stored = _load_stored_thread()
        if stored and stored != old and _thread_exists(stored):
            _thread_id = stored
            _thread_loaded = True
            _thread_origin = "stored"
            sys.stderr.write(f"[muse-shim] thread {old} was deleted; adopted the "
                             f"shared store's live thread {stored} instead of "
                             "creating a second one\n")
            _retire_legacy_store()
            return _thread_id
        _thread_id = _create_thread()
        _thread_loaded = True
        _thread_origin = "created"
        sys.stderr.write(f"[muse-shim] thread {old} was deleted; recreated as "
                         f"{_thread_id} (ALWAYS RECREATE rule)\n")
        _retire_legacy_store()
        return _thread_id

def cli_send(thread, text, wait):
    cli = find_muse_cli()
    try:
        out = _cli_json([cli, "send", text, "--wait", str(wait), "--thread", thread], wait + 60)
    except RuntimeError as e:
        if _looks_not_found(e):
            raise ThreadGoneError(str(e))
        raise
    reply = (out.get("reply") or {}).get("text") or out.get("text") or ""
    if not reply:
        raise RuntimeError(f"no reply within {wait}s (muse-cli note: {out.get('note')})")
    return reply

# ---------------------------------------------------------------- streaming

def stream_helper_cmd():
    """Command prefix that runs muse_stream.py, or None when unavailable.

    MUSE_STREAM_CMD (a shell-style command string) overrides everything
    (tests use it to point at a stub). Default: muse_stream.py sitting
    next to this file, run by the muse-cli pipx venv python (the only
    interpreter with the muse_cli package), discovered by resolving the
    muse-cli symlink, with the conventional pipx path as fallback."""
    override = os.environ.get("MUSE_STREAM_CMD")
    if override:
        return shlex.split(override)
    helper = pathlib.Path(__file__).resolve().parent / "muse_stream.py"
    if not helper.is_file():
        alt = pathlib.Path(os.environ.get("MUSE_BRIDGE_HOME", str(pathlib.Path.home() / ".local" / "share" / "muse-cli-bridge"))) / "muse_stream.py"
        if alt.is_file():
            helper = alt
        else:
            return None
    py = None
    try:
        cand = pathlib.Path(find_muse_cli()).resolve().parent / "python"
        if cand.exists():
            py = str(cand)
    except Exception:
        pass
    if not py:
        cand = pathlib.Path.home() / ".local" / "pipx" / "venvs" / "muse-cli" / "bin" / "python"
        if cand.exists():
            py = str(cand)
    if not py:
        return None
    return [py, str(helper)]

def cli_send_stream(thread, text, wait, on_delta):
    """One streaming turn via muse_stream.py. on_delta(chunk) is called
    with each reply text chunk as the agent writes it. Returns
    (final_text, {"via": ..., "diverged": bool}). Raises ThreadGoneError
    / RuntimeError with the same conventions as cli_send."""
    cmd = stream_helper_cmd()
    if not cmd:
        raise RuntimeError("stream helper unavailable (muse_stream.py or the "
                           "muse-cli venv python not found)")
    argv = cmd + ["--wait", str(wait)] + (["--thread", thread] if thread else [])
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    killer = threading.Timer(wait + 120, p.kill)
    killer.start()
    try:
        try:
            p.stdin.write(text)
            p.stdin.close()
        except Exception:
            pass
        final, via, diverged, err = None, None, False, None
        for line in p.stdout:
            try:
                ev = json.loads(line)
            except Exception:
                continue
            kind = ev.get("type")
            if kind == "delta":
                if ev.get("text"):
                    on_delta(ev["text"])
            elif kind == "final":
                final, via, diverged = ev.get("text") or "", ev.get("via"), bool(ev.get("diverged"))
            elif kind == "error":
                err = ev.get("message") or "muse-stream error"
        p.wait()
    finally:
        killer.cancel()
    if final is None:
        if err and _looks_not_found(err):
            raise ThreadGoneError(err)
        raise RuntimeError(err or "stream helper ended without a reply")
    return final, {"via": via, "diverged": diverged}

class _StreamClassifier:
    """Split a streaming reply into (streamable text) vs (tool call).

    The agent's tool replies are a single fenced ```muse-tool block and
    must be delivered atomically, never as visible text. Anything whose
    first non-space characters could still become that fence is buffered;
    the moment the text diverges from the fence it is classified as text
    and flows. Once classified as tool, everything stays buffered."""
    FENCE = "```muse-tool"

    def __init__(self):
        self.pending = ""
        self.mode = None  # None | "text" | "tool"
        self._emitted = []

    def feed(self, piece):
        """Return the text pieces that may be emitted to the client now."""
        if self.mode == "tool":
            return []
        self.pending += piece
        if self.mode == "text":
            out, self.pending = self.pending, ""
            if out:
                self._emitted.append(out)
            return [out] if out else []
        s = self.pending.lstrip()
        if not s:
            return []
        if s.startswith(self.FENCE):
            self.mode = "tool"
            return []
        if self.FENCE.startswith(s):
            return []  # still a strict prefix of the fence: keep waiting
        self.mode = "text"
        out, self.pending = self.pending, ""
        self._emitted.append(out)
        return [out]

    def emitted_text(self):
        return "".join(self._emitted)

# ---------------------------------------------------------------- rendering

def render_tools(tools):
    """Extract the caller's tool definitions (name, schema, description)."""
    fns = []
    for t in tools or []:
        fn = (t or {}).get("function") or {}
        if fn.get("name"):
            fns.append({"name": fn["name"], "args_schema": fn.get("parameters", {}),
                        "description": fn.get("description", "")})
    return fns

def _schema_type(sch):
    t = sch.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), "any")
    if not t:
        t = "object" if "properties" in sch else "any"
    if t == "array":
        items = sch.get("items") or {}
        t = f"array<{_schema_type(items) if isinstance(items, dict) else 'any'}>"
    return str(t)

def compact_tool_line(fn):
    """One line per tool for the prime: name, arg names with types
    (? = optional, enum values inlined when short), one-line description.
    The agent needs exactly this to emit a correct muse-tool call; the
    client's full nested JSON schemas (13 KB for Goose's 17 tools) do not
    improve call correctness and are not forwarded."""
    schema = fn.get("args_schema") or {}
    props = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    args = []
    for aname, asch in props.items():
        if not isinstance(asch, dict):
            asch = {}
        mark = "" if aname in required else "?"
        extra = ""
        enum = asch.get("enum")
        if isinstance(enum, list) and 0 < len(enum) <= 6:
            extra = "=" + "|".join(str(v) for v in enum)
        args.append(f"{aname}{mark}: {_schema_type(asch)}{extra}")
    desc = " ".join((fn.get("description") or "").split())
    if len(desc) > 140:
        desc = desc[:137] + "..."
    line = f"- {fn['name']}({', '.join(args)})"
    return f"{line}: {desc}" if desc else line

def prime_text(fns):
    lines = "\n".join(compact_tool_line(fn) for fn in fns)
    return ("[muse-shim protocol: you are being reached through an OpenAI-compatible shim by a local "
            "agent harness running on your Mac. The harness offers these tools "
            "(arg names and types; ? marks an optional arg):\n"
            f"{lines}\n"
            "To call one tool, reply with ONLY a fenced block: ```muse-tool {\"tool\": \"<tool name>\", \"args\": {<arguments>}} ``` "
            "using exactly the argument names listed for that tool. One call per reply. "
            "Tool results will arrive as user messages containing the tool output. "
            "The messages after this one are real user tasks, not a setup handshake: act on them "
            "directly (call a tool or answer), and do not reply by merely acknowledging this protocol. "
            "When you are done, reply in plain text with no muse-tool fence. "
            "Answer tersely: headline style, no restating context, no narrating tool use.]")

def _message_text(m):
    content = (m or {}).get("content")
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content or ""

def render_message(m):
    role = m.get("role", "user")
    if role in ("system", "developer"):
        # Client harness boilerplate (Goose's runs to ~22 KB). The agent
        # has its own instructions and the protocol prime governs this
        # endpoint; the client's system prompt is not forwarded.
        return (f"[{role}] (client {role} prompt omitted by muse-shim as harness "
                "boilerplate; the muse-shim protocol and the user messages govern "
                "this conversation)")
    content = _message_text(m)
    if role == "tool":
        content = content or ""
        if len(content) > TOOL_RESULT_CAP:
            # A giant dump (a whole file, a long log) must not ride
            # every subsequent turn; the agent can ask for more.
            content = (content[:TOOL_RESULT_CAP]
                       + f"\n... [truncated {len(content) - TOOL_RESULT_CAP} chars]")
        return f"[tool result for {m.get('name') or m.get('tool_call_id', 'tool')}]\n{content}"
    if role == "assistant" and m.get("tool_calls"):
        calls = ", ".join((c.get("function") or {}).get("name", "?") for c in m["tool_calls"])
        return f"[assistant previously called tools: {calls}] {content or ''}".strip()
    return f"[{role}] {content or ''}"

def build_send_text(key, messages, fns, thread):
    """Build the next turn's text for the one shim thread.

    Extending history -> send only the new tail. Non-extending history
    (new local conversation, compaction, rewrite) -> send only the newest
    user/tool-result message(s), prefixed with RESET_NOTE, in the SAME
    thread. First turn into a thread adopted from storage also gets the
    note (the local conversation is new to us even if the thread is not).
    Priming is (re)sent when this session has not primed this thread or
    the tool set changed."""
    tools_hash = hashlib.sha256(json.dumps(fns, sort_keys=True).encode()).hexdigest()[:16] if fns else ""
    rendered = [render_message(m) for m in messages]
    with _lock:
        sess = _sessions.setdefault(key, {"tools_hash": "", "primed_thread": None, "history": []})
        history = sess.get("history") or []
        extends = bool(history) and rendered[:len(history)] == history
        if not history:
            delta = rendered
            delta_msgs = list(messages)
            local_reset = _thread_origin == "stored"
        elif extends:
            delta = rendered[len(history):]
            delta_msgs = list(messages[len(history):])
            local_reset = False
        else:
            local_reset = True
            # Newest user/tool-result message(s): the trailing run of
            # user/tool messages after the last assistant message.
            tail = []
            for m in reversed(messages):
                if m.get("role") in ("user", "tool"):
                    tail.append(m)
                else:
                    break
            tail.reverse()
            delta_msgs = tail
            delta = [render_message(m) for m in tail] if tail else rendered[-1:]
            if not tail:
                delta_msgs = list(messages[-1:])
        need_prime = bool(fns) and (sess.get("primed_thread") != thread
                                    or tools_hash != sess.get("tools_hash"))
        sess["history"] = rendered
        sess["tools_hash"] = tools_hash
        sess["primed_thread"] = thread
    # Lean turn fast path: a tool-less turn whose delta is a single
    # short user message (ignoring system/developer entries, which are
    # stripped anyway) is forwarded as exactly that message: no reset
    # note, no role prefix, no prime (there are no tools to prime).
    # Session bookkeeping above still recorded the full rendered
    # history, so delta tracking for later turns is unaffected.
    # Deliberately NOT a fresh thread: lean in place, in the one shim
    # thread (a thread per trivial turn is the nine-chat spam this
    # design replaced).
    if not fns:
        substance = [m for m in delta_msgs if m.get("role") not in ("system", "developer")]
        if len(substance) == 1 and substance[0].get("role") == "user":
            raw = _message_text(substance[0])
            if raw.strip() and len(raw) <= LEAN_MAX_CHARS:
                return _with_effort(raw)
    parts = []
    if local_reset:
        parts.append(RESET_NOTE)
    if need_prime:
        parts.append(prime_text(fns))
    parts.extend(delta)
    return _with_effort("\n\n".join(p for p in parts if p) or "[empty message]")

def _with_effort(text):
    """Prompt-text effort control: when a level is set, its text is
    appended to the END of every send (see EFFORT_APPENDS)."""
    app = effort_append()
    return f"{text}\n\n{app}" if app else text

def parse_reply(reply):
    """Return (content, tool_calls). One fenced muse-tool block -> tool_calls.
    The JSON is extracted with a real decoder (raw_decode from the first
    brace) because tool arguments nest objects; a non-greedy regex up to the
    first closing brace silently truncates them."""
    m = re.search(r"```muse-tool\s*", reply or "")
    if not m:
        return reply, None
    try:
        start = reply.index("{", m.end())
        req, _end = json.JSONDecoder().raw_decode(reply[start:])
        name = req["tool"]
        args = req.get("args", {})
    except Exception:
        return reply, None
    call = {"id": "call_" + uuid.uuid4().hex[:24], "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}
    return None, [call]

# ---------------------------------------------------------------- title calls

OPENCODE_TITLE_HEAD = "Here is the first message of the conversation:"
OPENCODE_TITLE_TAIL = "Reply with only the title."

def is_title_call(messages):
    """Clients open sessions with tool-less title bookkeeping calls. It
    is client UI plumbing, not a user turn. Two shapes are known:
    Goose puts 'Generate a short title...' in a system message; OpenCode
    sends a user message quoting the first user message between
    'Here is the first message of the conversation:' and 'Reply with
    only the title.' The OpenCode shape was NOT detected before
    2026-11-13, so every OpenCode session burned a real agent turn on
    titling (visible in the shim thread as a spurious extra
    conversation, racing the actual first turn on the single lane)."""
    for m in messages or []:
        text = _message_text(m)
        if m.get("role") == "system" and TITLE_SYSTEM_MARKER in text:
            return True
        if (m.get("role") == "user" and OPENCODE_TITLE_HEAD in text
                and OPENCODE_TITLE_TAIL in text):
            return True
    return False

def local_title(messages):
    """A short title from the user's own first message: the text between
    the ---BEGIN/END USER MESSAGES--- markers when present, else the
    last user message; first four content words, capitalized. Heuristic
    on purpose: the alternative is a full agent turn spent titling."""
    text = ""
    for m in reversed(messages or []):
        if m.get("role") == "user":
            text = _message_text(m)
            break
    mm = re.search(r"---BEGIN USER MESSAGES---(.*?)---END USER MESSAGES---", text, re.S)
    if mm:
        text = mm.group(1)
    mm = re.search(r"<message>(.*?)</message>", text, re.S)  # OpenCode title shape
    if mm:
        text = mm.group(1)
    text = re.sub(r"<[^>]+>", " ", text)
    picked = []
    for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9'\-]*", text):
        if not picked and w.lower() in TITLE_STOPWORDS:
            continue
        picked.append(w)
        if len(picked) == 4:
            break
    title = " ".join(picked) or "Terminal session"
    return title[0].upper() + title[1:]

class _SSEWriter:
    """Lazy-headers SSE writer: nothing is sent until the first chunk,
    so a send that fails before any delta can still become a clean 502
    (or a thread-recreation retry) instead of a broken stream."""
    def __init__(self, handler, completion_id, created, model):
        self.h, self.id, self.created, self.model = handler, completion_id, created, model
        self.wrote = False
        self._role_sent = False

    def _start(self):
        if self.wrote:
            return
        self.wrote = True
        self.h.send_response(200)
        self.h.send_header("Content-Type", "text/event-stream")
        self.h.send_header("Cache-Control", "no-cache")
        self.h.end_headers()

    def chunk(self, delta, finish=None):
        self._start()
        obj = {"id": self.id, "object": "chat.completion.chunk", "created": self.created,
               "model": self.model,
               "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        self.h.wfile.write(f"data: {json.dumps(obj)}\n\n".encode())
        self.h.wfile.flush()

    def content(self, piece):
        delta = {"content": piece}
        if not self._role_sent:
            delta = {"role": "assistant", "content": piece}
            self._role_sent = True
        self.chunk(delta)

    def done(self):
        self._start()
        self.h.wfile.write(b"data: [DONE]\n\n")
        self.h.wfile.flush()

class Handler(BaseHTTPRequestHandler):
    wait = WAIT_DEFAULT
    def log_message(self, fmt, *args):
        sys.stderr.write("[muse-shim] " + (fmt % args) + "\n")
    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def _error(self, code, message):
        self._json(code, {"error": {"message": message, "type": "muse_shim_error", "code": code}})
    def do_GET(self):
        if self.path in ("/v1/models", "/models"):
            self._json(200, {"object": "list", "data": [
                {"id": MODEL_ID, "object": "model", "created": 0, "owned_by": "muse-cli-bridge"}]})
        elif self.path in ("/", "/health"):
            self._json(200, {"ok": True, "service": "muse-shim", "model": MODEL_ID})
        else:
            self._error(404, f"unknown path {self.path}")
    def do_POST(self):
        if self.path not in ("/v1/chat/completions", "/chat/completions"):
            self._error(404, f"unknown path {self.path}")
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception as e:
            self._error(400, f"bad JSON body: {e}")
            return
        cli = find_muse_cli()
        if not (cli and pathlib.Path(cli).exists()):
            self._error(500, "muse-cli is not installed on this machine; run `muse-cli-bridge auth` first")
            return
        messages = body.get("messages") or []
        fns = render_tools(body.get("tools"))
        # /effort commands are answered locally: no agent turn, no chat
        # traffic; the stored level steers later sends (see the effort
        # section above). Checked before any thread management.
        effort_reply = detect_effort_command(messages)
        if effort_reply is not None:
            sys.stderr.write(f"[muse-shim] /effort answered locally: {effort_reply!r}\n")
            self._write_completion(body, effort_reply, None)
            return
        # Client bookkeeping, answered locally: a session-title call is
        # not a user turn and never reaches the agent thread (it used to
        # cost a full agent round trip per client session).
        if (not fns and os.environ.get("MUSE_SHIM_LOCAL_TITLE", "1") != "0"
                and is_title_call(messages)):
            title = local_title(messages)
            sys.stderr.write(f"[muse-shim] title call answered locally: {title!r}\n")
            self._write_completion(body, title, None)
            return
        key = self.headers.get("X-Muse-Session") or "default"
        try:
            thread = ensure_thread()
            text = build_send_text(key, messages, fns, thread)
            sys.stderr.write(f"[muse-shim] payload {len(text.encode())}B "
                             f"stream={bool(body.get('stream'))} tools={len(fns)} key={key}\n")
            if body.get("stream"):
                self._stream_completion(body, thread, text, fns, key)
                return
            try:
                reply = cli_send(thread, text, self.wait)
            except ThreadGoneError:
                thread = _recreate_thread()
                retry = (prime_text(fns) + "\n\n" + text) if fns else text
                reply = cli_send(thread, retry, self.wait)
                with _lock:
                    if key in _sessions:
                        _sessions[key]["primed_thread"] = thread
        except Exception as e:
            self._error(502, str(e))
            return
        content, tool_calls = parse_reply(reply)
        self._write_completion(body, content, tool_calls)

    def _write_completion(self, body, content, tool_calls):
        """The classic completion shape (also the stream stub for replies
        that were produced locally, e.g. title calls)."""
        msg = {"role": "assistant", "content": content}
        finish = "stop"
        if tool_calls:
            msg["tool_calls"] = tool_calls
            finish = "tool_calls"
        completion_id = "chatcmpl-" + uuid.uuid4().hex[:24]
        created = int(time.time())
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        if body.get("stream"):
            chunk1 = {"id": completion_id, "object": "chat.completion.chunk", "created": created,
                      "model": body.get("model") or MODEL_ID,
                      "choices": [{"index": 0, "delta": msg, "finish_reason": None}]}
            chunk2 = {"id": completion_id, "object": "chat.completion.chunk", "created": created,
                      "model": body.get("model") or MODEL_ID,
                      "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}
            payload = "".join(f"data: {json.dumps(c)}\n\n" for c in (chunk1, chunk2)) + "data: [DONE]\n\n"
            data = payload.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self._json(200, {"id": completion_id, "object": "chat.completion", "created": created,
                         "model": body.get("model") or MODEL_ID,
                         "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                         "usage": usage})

    def _stream_completion(self, body, thread, text, fns, key):
        """True streaming: text deltas become SSE chunks as they land;
        a muse-tool reply is buffered whole and delivered atomically in
        the classic shape. Thread-gone before the first byte follows the
        ALWAYS RECREATE rule (recreate, re-prime, retry once)."""
        writer = _SSEWriter(self, "chatcmpl-" + uuid.uuid4().hex[:24],
                            int(time.time()), body.get("model") or MODEL_ID)
        classifier = _StreamClassifier()

        def on_delta(piece):
            for out_piece in classifier.feed(piece):
                writer.content(out_piece)

        try:
            try:
                final, _info = cli_send_stream(thread, text, self.wait, on_delta)
            except ThreadGoneError:
                if writer.wrote:
                    raise
                thread = _recreate_thread()
                retry = (prime_text(fns) + "\n\n" + text) if fns else text
                with _lock:
                    if key in _sessions:
                        _sessions[key]["primed_thread"] = thread
                final, _info = cli_send_stream(thread, retry, self.wait, on_delta)
            streamed = classifier.emitted_text()
            if classifier.mode == "tool":
                content, tool_calls = parse_reply(final)
            elif classifier.mode == "text":
                # Deltas already flowed; the canonical final can only add
                # a suffix (assembled appends are byte-identical to the
                # final in practice). If it ever diverged, the streamed
                # text stands and nothing more is appended.
                if final.startswith(streamed):
                    suffix = final[len(streamed):]
                    if suffix:
                        writer.content(suffix)
                content, tool_calls = final, None
            else:
                content, tool_calls = parse_reply(final)
            if tool_calls:
                writer.chunk({"role": "assistant", "content": None, "tool_calls": tool_calls})
                writer.chunk({}, finish="tool_calls")
            else:
                if classifier.mode is None and content:
                    writer.content(content)
                writer.chunk({}, finish="stop")
            writer.done()
        except Exception:
            if not writer.wrote:
                raise
            # The stream is already open; the only honest move left is to
            # close it cleanly and log, never a second response.
            sys.stderr.write("[muse-shim] stream failed after first byte; closing stream\n")
            try:
                writer.chunk({}, finish="stop")
                writer.done()
            except Exception:
                pass

def main():
    ap = argparse.ArgumentParser(prog="muse-shim",
        description="Localhost OpenAI-compatible shim in front of muse-cli (trial Goose/OpenCode unmodified)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("MUSE_SHIM_PORT", "8787")))
    ap.add_argument("--host", default="127.0.0.1", help="bind host (default localhost only)")
    ap.add_argument("--wait", type=int, default=WAIT_DEFAULT, help="seconds to wait per muse-cli reply")
    a = ap.parse_args()
    Handler.wait = a.wait
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"muse-shim listening on http://{a.host}:{a.port}/v1 (model {MODEL_ID}; transport muse-cli)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    main()
