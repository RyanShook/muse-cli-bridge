#!/usr/bin/env python3
"""muse-cli-bridge v1.8: terminal harness around muse-cli (Backend C transport).

muse-cli (nikships/muse-cli, pinned 0.3.14, NOT bundled here) is the transport:
it reaches your personal Muse agent, in a real side chat, on your Muse
plan, synchronously via `muse-cli send --wait`. It is not a harness.
This wrapper is the harness: it samples this machine's context
(sysinfo/cwd/git, plus user/project context files) and sends it as an
opening packet, runs a prompt-mediated local tool loop (the agent replies
with a fenced ```muse-tool JSON block; this process executes it on this
machine behind permission gates and returns the result with the next
send), and keeps a JSONL transcript that `--resume` can reopen. Stdlib
only. (The tested platform is macOS, so user-facing text says "Mac".)

v1.8: prompt-text effort control (/effort in the REPL or as a one-shot
  command writes the shared ~/.local/state/muse-cli-bridge/effort.json that
  muse-shim reads too; the level's text is appended to user prompts,
  which materially changes the depth and care of the reply; there is
  no separate API effort parameter through this transport) and a
  leaner context packet (v3: host, OS, cwd, time, protocol essentials
  only, no inventory bulk).

v1.7: ONE THREAD consolidation (docs/how-it-works.md). There is exactly one
  terminal side chat for the whole stack: muse-cli-bridge and muse-shim share a
  single thread store (~/.local/state/muse-cli-bridge/thread.json) and a single
  thread, titled "Terminal (muse-cli-bridge)". The per-directory thread
  records (threads-by-dir.json) are gone entirely: a plain run from ANY
  directory lands in the shared thread, and the legacy file is deleted
  on sight. The shim's old private store (shim-thread.json) is retired
  the same way. A fresh thread appears only via ALWAYS RECREATE below
  (the shared one provably deleted) or an explicit user command
  (--new-thread, /new, /switch).

v1.6 additions: real streaming. Replies print as the agent writes them
  (gateway delta events via muse_stream.py, the same helper the shim
  uses; see docs/streaming.md), with tool-call replies still delivered whole
  to the tool loop, never printed piecemeal. Falls back to the plain
  `send --wait` path when the stream helper is unavailable.

v1.5 additions over v2 (per the design notes):
  - tools: edit (search/replace with diff preview), glob, grep; read_file
    is chunked (offset/limit in lines).
  - corrective re-prompt: a malformed or unknown-tool muse-tool block gets
    a format-error message (error + correct format + example, the
    mini-SWE-agent textbased pattern) and retries inside the round limit,
    instead of the parse failure being returned as a tool result.
  - cwd pinning + path jail: every tool runs in the session cwd; a path
    outside the jail root needs an explicit gate prompt naming the path.
  - context files: ~/.config/muse-cli-bridge/MUSE-CLI-BRIDGE.md and ./.muse-cli-bridge.md.
  - permission modes readonly / approve / yolo (Cline-style), a config
    file at ~/.config/muse-cli-bridge/config.json (mode, allowlist patterns),
    and session-level "always allow this pattern" grants.
  - `muse-cli-bridge --resume [latest|<id>]` reopens a transcript + its thread.
  - in-session side chat switching in the REPL, like muse-cli's own session
    handling: /threads (list side chats via `muse-cli threads`, current
    marked), /switch <id-or-name>, /new [title], and /main (explicit switch
    to the main chat, gated by a y/n warning). Switching re-sends the
    context packet to the new thread, and transcripts are segmented per
    thread (one JSONL segment file per thread within the session).

ALWAYS RECREATE (standing rule): on every startup and
before the first send, verify the stored dedicated thread still exists
(muse-cli threads, with a muse-cli history probe for archived threads);
if it is missing, deleted, or its send fails as not-found, create exactly
one new thread with the standard title, persist its id to the shared
store, resend the context/protocol packet, and continue. Never create a
second thread while a live stored one exists, and never fail a run
because the thread was deleted. There is exactly ONE stored id: the
shared store muse-shim uses too (v1.7, docs/how-it-works.md). If the store was
meanwhile updated by the shim to a different live thread, adopt that
one instead of creating. The per-directory records that once shadowed
it (docs/how-it-works.md) are removed, not consulted.
(muse-shim implements the same rule against the same store.)

Tool protocol (also stated in the context packet sent to the agent):
  reply with ONLY: ```muse-tool {"tool": "sysinfo", "args": {}} ```
  one call per reply; plain text (no fence) ends the turn.
"""
import argparse, difflib, fnmatch, json, os, pathlib, platform, re, shlex, shutil, socket, subprocess, sys, threading, time, uuid

BASE = pathlib.Path(os.environ.get("MUSE_BRIDGE_HOME", str(pathlib.Path.home() / ".local" / "share" / "muse-cli-bridge")))
STATE = pathlib.Path.home() / ".local" / "state" / "muse-cli-bridge"
SESSIONS = STATE / "sessions"
THREAD_FILE = STATE / "thread.json"  # THE shared store (muse-shim uses it too)
LEGACY_THREADS_BY_DIR_FILE = STATE / "threads-by-dir.json"  # retired; deleted, never read
DRY_THREADS_FILE = STATE / "dry-run-threads.json"
MAIN_THREAD = "main"  # sentinel: muse-cli send without --thread lands in the main chat
CONFIG_DIR = pathlib.Path.home() / ".config" / "muse-cli-bridge"
CONFIG_FILE = CONFIG_DIR / "config.json"
USER_CONTEXT_FILE = CONFIG_DIR / "MUSE-CLI-BRIDGE.md"
CHAT_TITLE = "Terminal (muse-cli-bridge)"
VERSION = "1.8"

# ------------------------------------------- prompt-text effort control
# Shared with muse-shim: the shim reads this same file. The level is
# appended as instruction text inside the prompt, and that text
# materially changes the depth and care of the reply; there is no
# separate API effort parameter through this transport.
EFFORT_FILE = STATE / "effort.json"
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
    data = _load_json_file(EFFORT_FILE, {})
    lvl = data.get("level") if isinstance(data, dict) else None
    return lvl if lvl in EFFORT_APPENDS else None

def save_effort(level):
    _save_json_file(EFFORT_FILE, {"level": level})

def effort_append_text():
    lvl = load_effort()
    return EFFORT_APPENDS[lvl] if lvl else None

def handle_effort_command(arg):
    """Local /effort for the REPL and one-shot use. Returns the text to
    print; never sends anything to a thread."""
    arg = (arg or "").strip().lower()
    if arg in ("", "status"):
        cur = load_effort()
        return f"Effort: {cur}." if cur else "Effort: off (no effort text is appended)."
    if arg in EFFORT_APPENDS:
        save_effort(arg)
        return (f"Effort set to {arg}. The {arg} effort text will be appended "
                "to your prompts until changed.")
    return "Invalid effort level. Use one of: low, medium, high, max (or /effort status)."
MAX_ROUNDS = 10
OUT_CAP = 20000

TOOLS_SPEC = [
    {"name": "bash", "gated": True, "args": {"cmd": "string"},
     "desc": "run a shell command in the session cwd (60s timeout)"},
    {"name": "read_file", "gated": False, "args": {"path": "string", "offset": "int (first line, 0-based, default 0)", "limit": "int (lines, default 200)"},
     "desc": "read a file in chunks by line"},
    {"name": "write_file", "gated": True, "args": {"path": "string", "content": "string"},
     "desc": "write a whole file (diff preview at the gate)"},
    {"name": "edit", "gated": True, "args": {"path": "string", "search": "string (exact text to replace, must occur once unless replace_all)", "replace": "string", "replace_all": "bool (optional)"},
     "desc": "search/replace edit, Aider-style, diff preview at the gate"},
    {"name": "list_dir", "gated": False, "args": {"path": "string"},
     "desc": "list a directory"},
    {"name": "glob", "gated": False, "args": {"pattern": "string (e.g. **/*.py)", "path": "string (optional base dir)"},
     "desc": "find files by glob pattern under the base dir"},
    {"name": "grep", "gated": False, "args": {"pattern": "string (regex)", "path": "string (optional, default cwd)", "include": "string (optional filename glob, e.g. *.py)"},
     "desc": "search file contents by regex, capped at 100 matches"},
    {"name": "sysinfo", "gated": False, "args": {}, "desc": "fresh Mac inventory"},
    {"name": "ps", "gated": False, "args": {}, "desc": "top processes"},
]
GATED_TOOLS = {t["name"] for t in TOOLS_SPEC if t["gated"]}
TOOL_NAMES = [t["name"] for t in TOOLS_SPEC]
TOOL_RE = re.compile(r"```muse-tool\s*(\{.*?\})\s*```", re.S)

# ---------------------------------------------------------------- utilities

def run(cmd, timeout=15, cwd=None):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout, cwd=cwd)
        return (r.stdout + r.stderr).strip()
    except Exception as e:
        return f"(error: {e})"

def inventory(cwd=None):
    tools = {}
    for t in ["python3", "node", "npm", "git", "gh", "jq", "muse", "muse-cli", "claude", "codex", "brew", "tailscale", "rg", "curl"]:
        tools[t] = shutil.which(t)
    chip = run("sysctl -n machdep.cpu.brand_string", 5)
    ram = ""
    try:
        mem_bytes = int(run("sysctl -n hw.memsize", 5))
        ram = f"{mem_bytes / (1024 ** 3):.0f} GB" if mem_bytes > 0 else ""
    except Exception:
        ram = ""
    inv = {"hostname": socket.gethostname(), "whoami": os.environ.get("USER", ""),
           "os": run("sw_vers", 5), "uname": run("uname -a", 5), "arch": platform.machine(),
           "chip": chip, "ram_total": ram,
           "python": platform.python_version(), "cwd": cwd or os.getcwd(),
           "home": str(pathlib.Path.home()), "disk_root": run("df -h / | tail -1", 5),
           "process_count": run("ps ax | wc -l", 5), "tools_on_path": tools,
           "sampled_at_unix": int(time.time())}
    try:
        g = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=5, cwd=cwd)
        if g.returncode == 0:
            inv["git"] = {"root": g.stdout.strip(), "branch": run("git rev-parse --abbrev-ref HEAD", 5, cwd=cwd),
                          "status_short": run("git status --porcelain | head -40", 5, cwd=cwd)}
    except Exception:
        pass
    return inv

# ---------------------------------------------------------------- config

DEFAULT_CONFIG = {"mode": "approve", "allowlist": []}

def load_config(create=True):
    cfg = dict(DEFAULT_CONFIG)
    try:
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text())
            if isinstance(data, dict):
                cfg.update({k: data[k] for k in ("mode", "allowlist") if k in data})
        elif create:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, indent=1) + "\n")
    except Exception:
        pass
    if cfg.get("mode") not in ("readonly", "approve", "yolo"):
        cfg["mode"] = "approve"
    if not isinstance(cfg.get("allowlist"), list):
        cfg["allowlist"] = []
    return cfg

def load_context_files(cwd):
    out = []
    for label, p in (("user", USER_CONTEXT_FILE), ("project", pathlib.Path(cwd) / ".muse-cli-bridge.md")):
        try:
            if p.is_file():
                out.append({"source": label, "path": str(p), "content": p.read_text(errors="replace")[:8000]})
        except Exception:
            pass
    return out

# ---------------------------------------------------------------- gates

def _primary_arg(tool, args):
    if tool == "bash":
        return str(args.get("cmd", ""))
    return str(args.get("path", args.get("pattern", "")))

class Gatekeeper:
    """Permission modes: readonly / approve / yolo.

    A tool call needs a gate when the tool itself is gated (bash, write_file,
    edit) or when it touches a path outside the jail root. In approve mode an
    allowlist pattern (config) or a session grant can pre-approve; otherwise
    an interactive terminal is asked y (once) / a (always this pattern this
    session) / n. Headless approve mode denies gated calls unless the legacy
    --allow-bash flag is set or a pattern pre-approves them.
    """
    def __init__(self, mode, config, jail_root, interactive=False, allow_bash=False):
        self.mode = mode
        self.allowlist = [str(p) for p in config.get("allowlist", [])]
        self.jail_root = jail_root
        self.interactive = interactive
        self.allow_bash = allow_bash
        self.session_grants = set()

    def grant_key(self, tool, args):
        primary = _primary_arg(tool, args)
        if tool == "bash":
            primary = primary.strip().split(" ")[0] if primary.strip() else ""
            return f"bash:{primary}"
        if primary:
            p = pathlib.Path(os.path.expanduser(primary))
            return f"{tool}:{p.parent if not p.is_absolute() else p.parent}"
        return tool

    def pattern_strings(self, tool, args):
        primary = _primary_arg(tool, args)
        return [tool, f"{tool}:{primary}"]

    def preapproved(self, tool, args):
        pats = self.pattern_strings(tool, args)
        for pat in self.allowlist:
            if any(fnmatch.fnmatch(s, pat) for s in pats):
                return f"config allowlist pattern {pat!r}"
        key = self.grant_key(tool, args)
        if key in self.session_grants or tool in self.session_grants:
            return "session grant"
        return None

    def decide(self, tool, args, needs_gate, reason="", preview=""):
        """Return (allowed, why)."""
        if not needs_gate:
            return True, "ungated"
        label = tool + (f" ({reason})" if reason else "")
        if self.mode == "yolo":
            return True, "yolo mode"
        if self.mode == "readonly":
            return False, f"{label} denied: permission mode is readonly"
        pre = self.preapproved(tool, args)
        if pre:
            return True, pre
        if self.allow_bash and tool in GATED_TOOLS:
            return True, "--allow-bash"
        if not self.interactive:
            return False, f"{label} denied: gated, headless without --allow-bash (mode=approve)"
        print(f"[muse-cli-bridge gate] {label}: {_primary_arg(tool, args)[:200]}")
        if preview:
            print(preview[:4000])
        ans = input("[muse-cli-bridge] allow? [y]es once / [a]lways this pattern this session / [N]o ").strip().lower()
        if ans == "y":
            return True, "approved at terminal"
        if ans == "a":
            self.session_grants.add(self.grant_key(tool, args))
            return True, "approved at terminal (session grant)"
        return False, f"{label} denied by user at terminal"

# ---------------------------------------------------------------- paths / jail

class Session:
    def __init__(self, cwd):
        self.cwd = str(pathlib.Path(cwd).resolve())

    def resolve(self, raw):
        p = pathlib.Path(os.path.expanduser(str(raw or ".")))
        if not p.is_absolute():
            p = pathlib.Path(self.cwd) / p
        return p.resolve()

    def in_jail(self, path):
        try:
            pathlib.Path(path).relative_to(self.cwd)
            return True
        except ValueError:
            return False

# ---------------------------------------------------------------- tools

def _cap(s, cap=OUT_CAP):
    s = str(s)
    return s if len(s) <= cap else s[:cap] + f"\n... [truncated, {len(s)} chars total]"

def exec_tool(sess, gk, name, args):
    """Execute one tool call. Returns the result dict sent back to the agent."""
    args = args or {}
    # Path-bearing tools resolve inside the session cwd and jail-check first.
    path_tools = {"read_file", "write_file", "edit", "list_dir"}
    resolved = None
    if name in path_tools and args.get("path"):
        resolved = sess.resolve(args["path"])
    elif name in ("glob", "grep") and args.get("path"):
        resolved = sess.resolve(args["path"])
    out_of_jail = resolved is not None and not sess.in_jail(resolved)

    if name == "bash":
        ok, why = gk.decide(name, args, True, reason="shell execution")
        if not ok:
            return {"ok": False, "error": why}
        out = run(str(args.get("cmd", ""))[:4000], timeout=60, cwd=sess.cwd)
        return {"ok": True, "output": _cap(out)}
    if name == "sysinfo":
        return {"ok": True, "output": _cap(json.dumps(inventory(sess.cwd), indent=1))}
    if name == "ps":
        return {"ok": True, "output": _cap(run("ps aux | head -30", 10, cwd=sess.cwd))}
    if name == "read_file":
        if resolved is None:
            return {"ok": False, "error": "read_file requires args.path"}
        ok, why = gk.decide(name, args, out_of_jail, reason=f"path outside jail root {sess.cwd}: {resolved}")
        if not ok:
            return {"ok": False, "error": why}
        if not resolved.is_file():
            return {"ok": False, "error": f"not a file: {resolved}"}
        lines = resolved.read_text(errors="replace").splitlines()
        try:
            offset = max(0, int(args.get("offset", 0)))
            limit = min(1000, max(1, int(args.get("limit", 200))))
        except Exception:
            return {"ok": False, "error": "offset/limit must be integers"}
        chunk = lines[offset:offset + limit]
        head = f"[read_file {resolved}: lines {offset}-{offset + len(chunk)} of {len(lines)}]"
        return {"ok": True, "output": _cap(head + "\n" + "\n".join(chunk))}
    if name == "list_dir":
        target = resolved if resolved is not None else pathlib.Path(sess.cwd)
        ok, why = gk.decide(name, args, out_of_jail, reason=f"path outside jail root {sess.cwd}: {target}")
        if not ok:
            return {"ok": False, "error": why}
        if not target.is_dir():
            return {"ok": False, "error": f"not a dir: {target}"}
        return {"ok": True, "output": _cap("\n".join(sorted(os.listdir(target))))}
    if name == "glob":
        base = resolved if resolved is not None else pathlib.Path(sess.cwd)
        ok, why = gk.decide(name, args, out_of_jail, reason=f"path outside jail root {sess.cwd}: {base}")
        if not ok:
            return {"ok": False, "error": why}
        pattern = str(args.get("pattern", ""))
        if not pattern:
            return {"ok": False, "error": "glob requires args.pattern"}
        if not base.is_dir():
            return {"ok": False, "error": f"not a dir: {base}"}
        hits = []
        try:
            for p in sorted(base.glob(pattern)):
                if ".git" in p.parts:
                    continue
                hits.append(str(p))
                if len(hits) >= 200:
                    break
        except Exception as e:
            return {"ok": False, "error": f"bad glob pattern: {e}"}
        return {"ok": True, "output": _cap("\n".join(hits) if hits else "(no matches)")}
    if name == "grep":
        base = resolved if resolved is not None else pathlib.Path(sess.cwd)
        ok, why = gk.decide(name, args, out_of_jail, reason=f"path outside jail root {sess.cwd}: {base}")
        if not ok:
            return {"ok": False, "error": why}
        pattern = str(args.get("pattern", ""))
        if not pattern:
            return {"ok": False, "error": "grep requires args.pattern"}
        try:
            rx = re.compile(pattern)
        except re.error as e:
            return {"ok": False, "error": f"bad regex: {e}"}
        include = str(args.get("include", ""))
        files = [base] if base.is_file() else None
        if files is None:
            if not base.is_dir():
                return {"ok": False, "error": f"not a dir: {base}"}
            files = []
            for root, dirs, names in os.walk(base):
                dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")]
                for n in sorted(names):
                    if include and not fnmatch.fnmatch(n, include):
                        continue
                    files.append(pathlib.Path(root) / n)
        matches = []
        for f in files:
            try:
                if f.stat().st_size > 1_000_000:
                    continue
                for i, line in enumerate(f.read_text(errors="strict").splitlines(), 1):
                    if rx.search(line):
                        matches.append(f"{f}:{i}:{line[:200]}")
                        if len(matches) >= 100:
                            break
            except Exception:
                continue
            if len(matches) >= 100:
                break
        return {"ok": True, "output": _cap("\n".join(matches) if matches else "(no matches)")}
    if name == "write_file":
        if resolved is None:
            return {"ok": False, "error": "write_file requires args.path"}
        content = str(args.get("content", ""))[:200000]
        preview = ""
        if resolved.is_file():
            old = resolved.read_text(errors="replace")
            preview = "\n".join(difflib.unified_diff(old.splitlines(), content.splitlines(),
                                  fromfile=str(resolved), tofile=str(resolved) + " (new)", lineterm=""))
        else:
            preview = f"(new file: {resolved}, {len(content)} chars)"
        ok, why = gk.decide(name, args, True, reason="file write", preview=preview)
        if not ok:
            return {"ok": False, "error": why}
        if not resolved.parent.is_dir():
            return {"ok": False, "error": f"parent dir missing: {resolved.parent}"}
        resolved.write_text(content)
        return {"ok": True, "output": f"wrote {resolved} ({resolved.stat().st_size} bytes)", "diff": _cap(preview, 4000)}
    if name == "edit":
        if resolved is None:
            return {"ok": False, "error": "edit requires args.path"}
        search = args.get("search", args.get("old", ""))
        replace = args.get("replace", args.get("new", ""))
        if not isinstance(search, str) or search == "":
            return {"ok": False, "error": "edit requires a non-empty args.search"}
        if not resolved.is_file():
            return {"ok": False, "error": f"not a file: {resolved}"}
        old_text = resolved.read_text(errors="replace")
        count = old_text.count(search)
        if count == 0:
            return {"ok": False, "error": "edit search text not found in file"}
        if count > 1 and not args.get("replace_all"):
            return {"ok": False, "error": f"edit search text occurs {count} times; pass replace_all=true or a longer search"}
        new_text = old_text.replace(search, str(replace)) if args.get("replace_all") else old_text.replace(search, str(replace), 1)
        preview = "\n".join(difflib.unified_diff(old_text.splitlines(), new_text.splitlines(),
                              fromfile=str(resolved), tofile=str(resolved) + " (edited)", lineterm=""))
        ok, why = gk.decide(name, args, True, reason="file edit", preview=preview)
        if not ok:
            return {"ok": False, "error": why}
        resolved.write_text(new_text)
        return {"ok": True, "output": f"edited {resolved} ({count if args.get('replace_all') else 1} replacement)", "diff": _cap(preview, 4000)}
    return {"ok": False, "error": f"unknown tool: {name}"}

# ---------------------------------------------------------------- tool protocol parsing

def parse_tool_reply(text):
    """Return (kind, req, err). kind: 'final' | 'tool' | 'format_error'."""
    text = text or ""
    if "```muse-tool" not in text:
        return "final", None, None
    m = TOOL_RE.search(text)
    if not m:
        return "format_error", None, {"error": "muse-tool fence found but no complete JSON block could be extracted (unclosed fence or trailing garbage)", "raw": text[:500]}
    raw = m.group(1)
    try:
        req = json.loads(raw)
    except Exception as e:
        return "format_error", None, {"error": f"JSON inside the muse-tool fence is invalid: {e}", "raw": raw[:500]}
    if not isinstance(req, dict) or not req.get("tool"):
        return "format_error", None, {"error": "muse-tool JSON must be an object with a 'tool' field", "raw": raw[:500]}
    if req["tool"] not in TOOL_NAMES:
        return "format_error", None, {"error": f"unknown tool {req['tool']!r}; available tools: {', '.join(TOOL_NAMES)}", "raw": raw[:500]}
    if not isinstance(req.get("args", {}), dict):
        return "format_error", None, {"error": "'args' must be a JSON object", "raw": raw[:500]}
    return "tool", {"tool": req["tool"], "args": req.get("args", {})}, None

def format_error_message(err):
    return ("[muse-cli-bridge format_error] Your last reply contained a muse-tool block that could not be executed.\n"
            f"Error: {err.get('error')}\n"
            "Correct format: reply with ONLY one fenced block containing one JSON object, no prose around it:\n"
            "```muse-tool\n{\"tool\": \"read_file\", \"args\": {\"path\": \"README.md\", \"offset\": 0, \"limit\": 50}}\n```\n"
            f"Available tools: {json.dumps(TOOLS_SPEC)}\n"
            f"Your raw block (excerpt): {err.get('raw', '')}\n"
            "Fix the format and resend the tool call, or reply in plain text if you are done.")

def context_packet(inv, ctx_files, mode, jail_root):
    """Lean packet (v3): essentials only (host, OS, cwd, time, the
    protocol in compact form). The v2 packet embedded the full
    inventory JSON and the full tool spec JSON on every fresh thread;
    that bulk bought nothing and rode the thread forever."""
    os_line = str(inv.get("os") or "").splitlines()[0] if inv.get("os") else platform.platform()
    tools_line = ", ".join(f"{t['name']}({', '.join(t['args'])})" for t in TOOLS_SPEC)
    packet = (f"[muse-cli-bridge context packet v3: from your local terminal harness "
              f"(muse-cli-bridge v{VERSION}). Context, not a task.]\n"
              f"Mac: {inv.get('hostname', '')}, {os_line}, {inv.get('arch', '')}. "
              f"cwd and path jail: {jail_root} (paths outside need the user's approval). "
              f"Local time: {time.strftime('%Y-%m-%d %H:%M %Z')}. Permission mode: {mode}.\n")
    for cf in ctx_files:
        packet += f"\n[{cf['source']} context file {cf['path']}]\n{cf['content'][:2000]}\n"
    packet += (
        "Tool protocol: to use the Mac, reply with ONLY a fenced block like "
        "```muse-tool {\"tool\": \"sysinfo\", \"args\": {}} ```, one call per reply. "
        f"Tools: {tools_line}. The harness runs the call on the Mac (gated tools need "
        "your y/n) and returns the result as a [muse-cli-bridge tool_result] message; results "
        "may be truncated, noted in the text. A malformed call gets a [muse-cli-bridge "
        "format_error] correction; fix and resend. When done, reply in plain text, "
        "tersely: headline style, no restating context, no narrating tool use.")
    return packet

# ---------------------------------------------------------------- transport

def find_muse_cli():
    return shutil.which("muse-cli") or str(pathlib.Path.home() / ".local" / "bin" / "muse-cli")

MISSING_MSG = """muse-cli-bridge: muse-cli is not installed on this Mac, so live mode is unavailable.
One-time switch-on, run at the Mac:  muse-cli-bridge auth
  (logs in at muse.ai in your browser first; it installs pinned muse-cli==0.3.14,
   runs muse-cli auth export from your browser cookies with your Keychain Allow
   click, then muse-cli status. See the README Install section.)
Until then, `muse-cli-bridge --dry-run "prompt"` exercises context + the tool loop locally."""

def _load_json_file(path, default):
    try:
        if path.is_file():
            data = json.loads(path.read_text())
            return data if isinstance(data, type(default)) else default
    except Exception:
        pass
    return default

def _save_json_file(path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1) + "\n")
    except Exception:
        pass

NOT_FOUND_MARKERS = ("not_found", "session not found", "status=404")

def _looks_not_found(text):
    low = str(text).lower()
    return any(m in low for m in NOT_FOUND_MARKERS)

def stream_helper_cmd():
    """Command prefix that runs muse_stream.py, or None when unavailable.
    MUSE_STREAM_CMD (a shell-style command string) overrides everything
    (tests point it at a stub). Default: muse_stream.py sitting next to
    this file, run by the muse-cli pipx venv python (the only
    interpreter with the muse_cli package), discovered by resolving the
    muse-cli symlink, with the conventional pipx path as fallback."""
    override = os.environ.get("MUSE_STREAM_CMD")
    if override:
        return shlex.split(override)
    helper = pathlib.Path(__file__).resolve().parent / "muse_stream.py"
    if not helper.is_file():
        alt = BASE / "muse_stream.py"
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

class StreamPrinter:
    """Prints a reply incrementally as deltas arrive, without ever
    printing a tool call piecemeal.

    Anything whose first non-space characters could still become the
    ```muse-tool fence is buffered; if the reply IS a tool call it is
    never printed live (converse prints it whole at the end, as before
    streaming). Text is printed with a small holdback tail so a server
    side edit of the last few characters is not printed twice.
    finish(final) reconciles against the canonical final text and
    returns ("streamed", None) when the reply is fully printed, or
    ("print", final) when converse must print it whole."""
    FENCE = "```muse-tool"
    HOLDBACK = 24

    def __init__(self, out=None):
        self.out = out or sys.stdout
        self.buf = ""
        self.printed = ""
        self.mode = None  # None | "text" | "tool"

    def _emit(self, piece):
        self.out.write(piece)
        self.out.flush()
        self.printed += piece

    def feed(self, chunk):
        self.buf += chunk
        if self.mode == "tool":
            return
        if self.mode is None:
            s = self.buf.lstrip()
            if not s:
                return
            if s.startswith(self.FENCE):
                self.mode = "tool"
                return
            if self.FENCE.startswith(s):
                return  # still a strict prefix of the fence
            self.mode = "text"
        if len(self.buf) > self.HOLDBACK:
            piece, self.buf = self.buf[:-self.HOLDBACK], self.buf[-self.HOLDBACK:]
            self._emit(piece)

    def finish(self, final):
        if self.mode == "text":
            if final.startswith(self.printed):
                rest = final[len(self.printed):]
                if rest:
                    self._emit(rest)
                self.out.write("\n")
                self.out.flush()
                return ("streamed", None)
            return ("print", final)  # diverged from what was printed; print whole
        return ("print", final)

class Transport:
    """Live transport via muse-cli, or a scripted dry-run transport.

    Thread state is mutable so the REPL can switch side chats in-session
    (like muse-cli's own session handling): self.current holds the active
    thread id, or the MAIN_THREAD sentinel for the main chat (muse-cli send
    without --thread). Switching is done by switch_thread(); the caller
    re-sends the context packet afterwards.
    """
    def __init__(self, wait=300, thread=None, new_thread=False, dry_run=False, simulate=None,
                 log=lambda o: None, project_dir=None):
        self.wait, self.new_thread, self.dry_run = wait, new_thread, dry_run
        self.thread_override, self.log = thread, log
        self.project_dir = project_dir
        self.simulate = list(simulate or [])
        self.cli = find_muse_cli()
        self.current = None
        self.context_provider = None  # callable -> context packet text, for thread recreation
        if not dry_run and not (self.cli and pathlib.Path(self.cli).exists()):
            print(MISSING_MSG, file=sys.stderr)
            sys.exit(3)
    def _cli_json(self, argv, timeout):
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise RuntimeError(f"{argv[1]} failed ({r.returncode}): {(r.stderr or r.stdout)[:800]}")
        return json.loads(r.stdout)
    # ---- thread persistence: ONE shared store for the whole stack.
    # thread.json is the only record; muse-shim reads/writes it too, so
    # both harnesses always name the same single side chat. The retired
    # per-directory records (threads-by-dir.json) are deleted on sight
    # and never consulted: they are what minted a fresh side chat per
    # stale directory (docs/how-it-works.md).
    def _drop_legacy_by_dir(self):
        try:
            if LEGACY_THREADS_BY_DIR_FILE.is_file():
                LEGACY_THREADS_BY_DIR_FILE.unlink()
        except Exception:
            pass
    def _persisted_thread(self):
        rec = _load_json_file(THREAD_FILE, {})
        return rec.get("thread_id") or None
    def persist_thread(self, tid, title=None):
        if self.dry_run or tid == MAIN_THREAD:
            return
        _save_json_file(THREAD_FILE, {"thread_id": tid, "title": title or CHAT_TITLE})
    # ---- dry-run fake thread registry (pure dry-run needs no muse-cli)
    def _dry_threads(self):
        rows = None
        try:
            if DRY_THREADS_FILE.is_file():
                data = json.loads(DRY_THREADS_FILE.read_text())
                if isinstance(data, list):
                    rows = data
        except Exception:
            rows = None
        if rows is None:
            rows = [{"session_id": MAIN_THREAD, "title": "Main chat", "thread": False, "updated": ""},
                    {"session_id": "dry-run-thread", "title": CHAT_TITLE, "thread": True, "updated": ""}]
            _save_json_file(DRY_THREADS_FILE, rows)
        return rows
    # ---- thread operations
    def list_threads(self):
        """Side chats via muse-cli's own session listing (`muse-cli threads`)."""
        if self.dry_run:
            return self._dry_threads()
        rows = self._cli_json([self.cli, "threads"], 60)
        return rows if isinstance(rows, list) else []
    def start_thread(self, title):
        if self.dry_run:
            rows = self._dry_threads()
            tid = "dry-run-" + uuid.uuid4().hex[:6]
            rows.append({"session_id": tid, "title": title, "thread": True, "updated": ""})
            _save_json_file(DRY_THREADS_FILE, rows)
            return tid
        out = self._cli_json([self.cli, "session-start", "--title", title], 60)
        tid = out.get("session_id") or out.get("id")
        if not tid:
            raise RuntimeError(f"session-start returned no id: {str(out)[:300]}")
        return tid
    def _thread_exists(self, tid):
        """True unless the thread is provably gone (ALWAYS RECREATE rule).
        Checks `muse-cli threads` (active list), then a `muse-cli history`
        probe (an archived thread still exists and must not be duplicated;
        a deleted one returns a gateway not_found). Any inconclusive
        failure counts as existing: never create a second thread on a
        guess."""
        if self.dry_run or tid == MAIN_THREAD:
            return True
        try:
            rows = self.list_threads()
            if any(r.get("session_id") == tid for r in rows):
                return True
        except Exception:
            pass
        try:
            r = subprocess.run([self.cli, "history", "--thread", tid, "--limit", "1"],
                               capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                return True
            if _looks_not_found((r.stderr or "") + (r.stdout or "")):
                return False
        except Exception:
            pass
        return True
    def _recreate_thread(self, dead_tid, reason):
        """ALWAYS RECREATE: the stored thread is proven dead. First
        re-read the shared store: the shim may already have recreated
        the thread and updated the store, in which case adopt its id
        (the two harnesses must never hold different ids). Only when
        the store still names the corpse (or nothing live) create
        exactly one fresh thread with the standard title and persist
        its id to the shared store."""
        if not self.dry_run:
            stored = self._persisted_thread()
            if stored and stored != dead_tid and self._thread_exists(stored):
                self.current = stored
                self.log({"event": "thread_adopted_from_store", "from": dead_tid,
                          "to": stored, "reason": reason})
                print(f"[muse-cli-bridge] stored thread {dead_tid} no longer exists; adopted "
                      f"the shared store's live thread ({stored}) instead of creating "
                      "a second one.", file=sys.stderr)
                return stored
        new_tid = self.start_thread(CHAT_TITLE)
        self.current = new_tid
        self.persist_thread(new_tid, CHAT_TITLE)
        self.log({"event": "thread_recreated", "from": dead_tid, "to": new_tid, "reason": reason})
        print(f"[muse-cli-bridge] stored thread {dead_tid} no longer exists; created a fresh "
              f"one ({new_tid}) and will resend the context packet.", file=sys.stderr)
        return new_tid
    def ensure_thread(self):
        if self.current:
            return self.current
        if self.thread_override:
            self.current = self.thread_override
            return self.current
        if self.dry_run:
            self.current = "dry-run-thread"
            return self.current
        self._drop_legacy_by_dir()
        if not self.new_thread:
            stored = self._persisted_thread()
            if stored:
                if self._thread_exists(stored):
                    self.current = stored
                    return stored
                return self._recreate_thread(stored, "stored_thread_missing")
        self.current = self.start_thread(CHAT_TITLE)
        self.persist_thread(self.current, CHAT_TITLE)
        return self.current
    def switch_thread(self, tid):
        self.current = tid
        self.thread_override = tid
        return tid
    def send(self, text):
        self.log({"event": "send", "dry_run": self.dry_run, "thread": self.current, "text": text[:4000]})
        if self.dry_run:
            if self.simulate:
                reply = self.simulate.pop(0)
            else:
                reply = "(dry-run) simulated final reply: tool loop completed."
            self.log({"event": "reply", "dry_run": True, "thread": self.current, "text": reply[:4000]})
            return reply
        tid = self.ensure_thread()
        try:
            return self._send_once(tid, text)
        except RuntimeError as e:
            # ALWAYS RECREATE: the thread was deleted mid-session (or the
            # startup check raced a deletion). Create exactly one fresh
            # thread, resend the context/protocol packet, retry the send.
            if tid == MAIN_THREAD or not _looks_not_found(e):
                raise
            new_tid = self._recreate_thread(tid, "send_not_found")
            if self.context_provider:
                try:
                    self._send_once(new_tid, self.context_provider())
                except Exception:
                    pass  # the retried send below is the one that must work
            return self._send_once(new_tid, text)
    def _send_once(self, tid, text):
        argv = [self.cli, "send", text, "--wait", str(self.wait)]
        if tid != MAIN_THREAD:
            argv += ["--thread", tid]
        out = self._cli_json(argv, self.wait + 60)
        reply = (out.get("reply") or {}).get("text") or out.get("text") or ""
        self.log({"event": "reply", "thread": tid, "text": reply[:4000]})
        if not reply:
            raise RuntimeError(f"no reply within {self.wait}s (muse-cli note: {out.get('note')})")
        return reply
    def send_stream(self, text, on_delta=None):
        """Like send(), but the reply streams: on_delta(chunk) fires with
        each text delta as the agent writes it (muse_stream.py, gateway
        delta events). The full reply text is still returned whole for
        the tool loop. Falls back to plain send() when the stream helper
        is unavailable; ALWAYS RECREATE applies exactly as in send()."""
        if self.dry_run:
            if self.simulate:
                reply = self.simulate.pop(0)
            else:
                reply = "(dry-run) simulated final reply: tool loop completed."
            self.log({"event": "send", "dry_run": True, "thread": self.current,
                      "text": text[:4000], "stream": True})
            self.log({"event": "reply", "dry_run": True, "thread": self.current, "text": reply[:4000]})
            if on_delta:
                on_delta(reply)
            return reply
        cmd = stream_helper_cmd()
        if not cmd:
            reply = self.send(text)
            if on_delta:
                on_delta(reply)
            return reply
        self.log({"event": "send", "dry_run": False, "thread": self.current,
                  "text": text[:4000], "stream": True})
        tid = self.ensure_thread()
        try:
            return self._stream_once(cmd, tid, text, on_delta)
        except RuntimeError as e:
            if tid == MAIN_THREAD or not _looks_not_found(e):
                raise
            new_tid = self._recreate_thread(tid, "stream_send_not_found")
            if self.context_provider:
                try:
                    self._send_once(new_tid, self.context_provider())
                except Exception:
                    pass  # the retried send below is the one that must work
            return self._stream_once(cmd, new_tid, text, on_delta)
    def _stream_once(self, cmd, tid, text, on_delta):
        argv = list(cmd) + ["--wait", str(self.wait)]
        if tid != MAIN_THREAD:
            argv += ["--thread", tid]
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        killer = threading.Timer(self.wait + 120, p.kill)
        killer.start()
        try:
            try:
                p.stdin.write(text)
                p.stdin.close()
            except Exception:
                pass
            final = None
            for line in p.stdout:
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                kind = ev.get("type")
                if kind == "delta":
                    if on_delta and ev.get("text"):
                        on_delta(ev["text"])
                elif kind == "final":
                    final = ev.get("text") or ""
                elif kind == "error":
                    raise RuntimeError(ev.get("message") or "muse-stream error")
            p.wait()
        finally:
            killer.cancel()
        if final is None:
            raise RuntimeError(f"no reply within {self.wait}s (stream helper ended without a final)")
        self.log({"event": "reply", "thread": tid, "text": final[:4000], "stream": True})
        return final

def resolve_thread(query, rows):
    """Match a /switch argument against the thread list: exact id, id
    prefix, exact title (case-insensitive), then title substring."""
    q = (query or "").strip()
    if not q:
        return None
    if q.lower() == "main":
        return {"session_id": MAIN_THREAD, "title": "Main chat"}
    for r in rows:
        if r.get("session_id") == q:
            return r
    for r in rows:
        if str(r.get("session_id", "")).startswith(q):
            return r
    for r in rows:
        if str(r.get("title", "")).lower() == q.lower():
            return r
    for r in rows:
        if q.lower() in str(r.get("title", "")).lower():
            return r
    return None

# ---------------------------------------------------------------- auth (behavior unchanged from v2)

PINNED_MUSE_CLI = "muse-cli==0.3.14"
COOKIE_WARNING = (
    "WARNING, read before continuing: muse-cli auth works from your muse.ai BROWSER COOKIES.\n"
    "`muse-cli auth export` reads the cookies (including the hatch_sess login cookie) out of\n"
    "your Mac browser, asking once for a macOS Keychain Allow click, and stores them in\n"
    "~/.config/muse-cli/cookies.txt with 0600 permissions. That file IS a full muse.ai login:\n"
    "anyone who reads it can impersonate your Muse account until the session expires.\n"
    "Cookies stay on this Mac only. muse-cli-bridge never reads, prints, copies, or logs cookie\n"
    "values, and nothing in this setup sends them to the VM, the repo, or anywhere else.")

def cmd_auth(dry_run=False):
    print("muse-cli-bridge auth: live switch-on for the muse-cli transport.\n")
    print(COOKIE_WARNING + "\n")
    cli = find_muse_cli()
    have_cli = bool(cli and pathlib.Path(cli).exists())
    pipx = shutil.which("pipx")
    installer = None
    if not have_cli:
        installer = (["pipx", "install", PINNED_MUSE_CLI] if pipx else
                     [sys.executable, "-m", "pip", "install", "--user", PINNED_MUSE_CLI])
    plan = [
        ("1. transport", "already installed: " + cli if have_cli else
         f"install pinned {PINNED_MUSE_CLI} via: {' '.join(installer)} "
         f"({'pipx' if pipx else 'pip --user'})"),
        ("2. auth export", "muse-cli auth export  (reads muse.ai browser cookies; "
         "approve the Keychain Allow click; be logged in at muse.ai in the browser first)"),
        ("3. status", "muse-cli status"),
    ]
    for name, desc in plan:
        print(f"  {name}: {desc}")
    if dry_run:
        print("\n(dry-run: nothing was installed, exported, or run.)")
        return 0
    if not have_cli:
        print(f"\nInstalling {PINNED_MUSE_CLI} ...")
        r = subprocess.run(installer)
        if r.returncode != 0:
            print(f"muse-cli-bridge auth FAILED at install (exit {r.returncode}). "
                  "Fix the installer error above, then rerun `muse-cli-bridge auth`.", file=sys.stderr)
            return 1
        cli = find_muse_cli()
        if not (cli and pathlib.Path(cli).exists()):
            print("muse-cli-bridge auth FAILED: muse-cli still not on PATH after install. "
                  "Open a new terminal (PATH may need a refresh) and rerun.", file=sys.stderr)
            return 1
        print(f"Installed: {cli}")
    print("\nRunning `muse-cli auth export` (watch for the Keychain Allow dialog) ...")
    r = subprocess.run([cli, "auth", "export"])
    if r.returncode != 0:
        print("muse-cli-bridge auth FAILED at auth export. Usual causes: not logged in at muse.ai "
              "in your browser, no muse.ai tab open, or the Keychain prompt was declined. "
              "Fix that, then rerun `muse-cli-bridge auth`.", file=sys.stderr)
        return 1
    print("\nRunning `muse-cli status` ...")
    r = subprocess.run([cli, "status"])
    if r.returncode != 0:
        print("muse-cli-bridge auth: export finished but `muse-cli status` failed (exit "
              f"{r.returncode}). Run `muse-cli status` by hand to see the gateway error.", file=sys.stderr)
        return 1
    print("\nLive mode is ON. Try: muse-cli-bridge \"what do you know about this Mac from the context packet?\"")
    return 0

# ---------------------------------------------------------------- resume

def find_session_file(which):
    files = sorted(SESSIONS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    if not files:
        return None
    if which in (None, "latest"):
        mains = [f for f in files if "--" not in f.stem]
        return (mains or files)[-1]
    for f in files:
        if f.stem == which or f.stem.startswith(which):
            return f
    p = SESSIONS / (which if which.endswith(".jsonl") else which + ".jsonl")
    return p if p.is_file() else None

def load_transcript(path):
    events = []
    for line in path.read_text(errors="replace").splitlines():
        try:
            events.append(json.loads(line))
        except Exception:
            continue
    return events

def transcript_summary(events, last=8):
    out = []
    for ev in events[-last:]:
        kind = ev.get("event", "?")
        text = ev.get("text") or ""
        if kind == "tool_result":
            text = f"{ev.get('tool')}: {json.dumps(ev.get('result'))[:300]}"
        out.append(f"- {kind}: {str(text)[:300]}")
    return "\n".join(out)

# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(prog="muse-cli-bridge",
        description="Terminal harness for a personal Muse agent via muse-cli")
    ap.add_argument("words", nargs="*")
    ap.add_argument("--wait", type=int, default=300, help="seconds to wait per reply")
    ap.add_argument("--thread", default=None, help="existing muse-cli thread/session id")
    ap.add_argument("--new-thread", action="store_true", help="start a fresh side chat")
    ap.add_argument("--allow-bash", action="store_true", help="allow gated tools headless (legacy v2 flag; approve mode)")
    ap.add_argument("--mode", choices=["readonly", "approve", "yolo"], default=None,
                    help="permission mode (default: config file, else approve)")
    ap.add_argument("--jail", default=None, help="jail root / session cwd (default: current directory)")
    ap.add_argument("--resume", nargs="?", const="latest", default=None,
                    help="resume a session transcript: latest, or a session id")
    ap.add_argument("--dry-run", action="store_true", help="no muse-cli: show context packet, run tool loop against simulated replies")
    ap.add_argument("--simulate", action="append", default=[],
                    help="dry-run: next simulated agent reply (repeatable)")
    a = ap.parse_args()
    words = list(a.words)
    if words and words[0] in ("auth", "setup"):
        sys.exit(cmd_auth(dry_run=a.dry_run))
    if words and words[0] == "sysinfo":
        print(json.dumps(inventory(), indent=1)); return
    if words and words[0] == "tools":
        print(json.dumps(TOOLS_SPEC, indent=1)); return
    config = load_config()
    mode = a.mode or config.get("mode", "approve")
    if words and words[0] == "config":
        print(json.dumps({"config_file": str(CONFIG_FILE), "effective": {"mode": mode, "allowlist": config.get("allowlist", [])}}, indent=1)); return
    if words and words[0] == "/effort":
        # Local command: writes the shared effort.json, sends nothing.
        print(handle_effort_command(words[1] if len(words) > 1 else "")); return
    if words and words[0] == "tool":
        # Direct local tool execution through the same gates/jail (debugging, tests).
        if len(words) < 2:
            print("usage: muse-cli-bridge tool <name> '<json args>'", file=sys.stderr); sys.exit(2)
        try:
            targs = json.loads(words[2]) if len(words) > 2 else {}
        except Exception as e:
            print(f"bad args JSON: {e}", file=sys.stderr); sys.exit(2)
        sess = Session(a.jail or os.getcwd())
        gk = Gatekeeper(mode, config, sess.cwd, interactive=sys.stdin.isatty(), allow_bash=a.allow_bash)
        print(json.dumps(exec_tool(sess, gk, words[1], targs), indent=1)); return
    if words and words[0] == "exec":
        words = words[1:]

    SESSIONS.mkdir(parents=True, exist_ok=True)

    # ---- session / resume bookkeeping
    resume_events, resume_thread = None, None
    if a.resume:
        path = find_session_file(a.resume)
        if path is None:
            print(f"muse-cli-bridge: no transcript found for --resume {a.resume} in {SESSIONS}", file=sys.stderr)
            sys.exit(2)
        resume_events = load_transcript(path)
        session_id = path.stem
        log_path = path
        for ev in resume_events:
            if ev.get("event") in ("thread", "segment_start") and ev.get("thread_id"):
                resume_thread = ev["thread_id"]
        start_ctx = next((ev.get("context") or {} for ev in resume_events if ev.get("event") == "session_start"), {})
        saved_cwd = start_ctx.get("cwd")
        if not a.jail and saved_cwd and pathlib.Path(saved_cwd).is_dir():
            os.chdir(saved_cwd)
        print(f"[muse-cli-bridge] resuming session {session_id} ({len(resume_events)} transcript events, thread {resume_thread or 'unknown'})")
    else:
        session_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        log_path = SESSIONS / f"{session_id}.jsonl"
    log_target = {"path": log_path}
    def log(obj):
        obj = dict(obj); obj["ts"] = int(time.time()); obj["session_id"] = session_id
        with open(log_target["path"], "a") as f:
            f.write(json.dumps(obj) + "\n")
    def seg_name(tid):
        if tid == MAIN_THREAD:
            return "main"
        return re.sub(r"[^A-Za-z0-9_-]", "", str(tid))[-12:] or "thread"
    def set_segment(tid):
        """Transcripts are segmented per thread: after a switch, events go
        to <session>--<thread>.jsonl next to the main session file."""
        p = SESSIONS / f"{session_id}--{seg_name(tid)}.jsonl"
        log_target["path"] = p
        log({"event": "segment_start", "thread_id": tid, "segment_file": p.name})

    sess = Session(a.jail or os.getcwd())
    inv = inventory(sess.cwd)
    ctx_files = load_context_files(sess.cwd)
    if resume_events is None:
        log({"event": "session_start", "dry_run": a.dry_run, "version": VERSION, "mode": mode, "context": inv})
    else:
        log({"event": "session_resumed", "dry_run": a.dry_run, "version": VERSION, "mode": mode,
             "prior_events": len(resume_events)})
    simulate = list(a.simulate)
    if a.dry_run and not simulate and resume_events is None:
        simulate = ['```muse-tool {"tool": "sysinfo", "args": {}} ```']
    thread_arg = a.thread or resume_thread
    t = Transport(wait=a.wait, thread=thread_arg, new_thread=a.new_thread,
                  dry_run=a.dry_run, simulate=simulate, log=log, project_dir=sess.cwd)
    tid = t.ensure_thread()
    log({"event": "thread", "thread_id": tid})
    set_segment(tid)

    if resume_events is not None:
        packet = ("[muse-cli-bridge resume packet: this session is resuming in the same side chat. "
                  "The context packet and tool protocol from the start of this thread still apply. "
                  f"Permission mode now: {mode}. Jail root: {sess.cwd}.]\n"
                  "Recent transcript (from the local harness log):\n" + transcript_summary(resume_events))
    else:
        packet = context_packet(inv, ctx_files, mode, sess.cwd)
    t.context_provider = lambda: packet  # resent if the thread is recreated mid-session
    def send_context(packet_text, event_name):
        t.log({"event": event_name, "thread": t.current, "text": packet_text})
        if a.dry_run:
            print(f"[muse-cli-bridge dry-run] {event_name} that would be sent to thread {t.current}:\n" + packet_text + "\n")
        else:
            t.send(packet_text)  # opening/switch context message; reply is context ack, not shown
    send_context(packet, "resume_packet" if resume_events is not None else "context_packet")

    def do_switch(new_tid, title):
        old = t.current
        t.switch_thread(new_tid)
        t.persist_thread(new_tid, title)
        log({"event": "thread_switch", "from": old, "to": new_tid, "title": title})
        set_segment(new_tid)
        pkt = (f"[muse-cli-bridge: this thread ({title}) was just selected from your local terminal harness; "
               "the context packet is re-sent below so you have the Mac context and tool protocol here.]\n"
               + context_packet(inv, ctx_files, mode, sess.cwd))
        send_context(pkt, "context_packet")
        print(f"[muse-cli-bridge] now talking to: {title} ({new_tid})")

    def converse(prompt, interactive):
        gk = Gatekeeper(mode, config, sess.cwd, interactive=interactive, allow_bash=a.allow_bash)
        msg = prompt
        app = effort_append_text()  # prompt-text effort control (shared effort.json)
        if app:
            msg = prompt + "\n\n" + app
        for _ in range(MAX_ROUNDS):
            printer = StreamPrinter()
            reply = t.send_stream(msg, on_delta=printer.feed)
            action, whole = printer.finish(reply)
            if action == "print":
                print(whole)
            kind, req, err = parse_tool_reply(reply)
            if kind == "final":
                return reply
            if kind == "format_error":
                log({"event": "format_error", "error": err})
                print(f"[muse-cli-bridge] format_error: {err.get('error')}")
                msg = format_error_message(err)
                continue
            print(f"[muse-cli-bridge] tool_call: {req['tool']} {req['args']}")
            result = exec_tool(sess, gk, req["tool"], req["args"])
            log({"event": "tool_result", "tool": req["tool"], "result": result})
            print(f"[muse-cli-bridge] tool result: {str(result)[:300]}")
            msg = "[muse-cli-bridge tool_result] " + json.dumps(result)[:15000]
        return "(tool round limit reached)"
    if words:
        converse(" ".join(words), interactive=False)
    else:
        print(f"muse-cli-bridge v{VERSION} interactive (mode={mode}, jail={sess.cwd}, thread={t.current}). "
              "Commands: /threads /switch <id-or-name> /new [title] /main /effort [level] /help. Ctrl-D / 'exit' to quit.")
        while True:
            try:
                line = input("muse-cli-bridge> ").strip()
            except EOFError:
                break
            if line in ("exit", "quit"):
                break
            if not line:
                continue
            if line.startswith("/"):
                parts = line.split(None, 1)
                cmd = parts[0].lower()
                arg = parts[1].strip() if len(parts) > 1 else ""
                if cmd == "/help":
                    print("  /threads            list side chats (current marked *)\n"
                          "  /switch <id|name>   switch to a side chat by id, id prefix, or title\n"
                          "  /new [title]        start a fresh side chat and switch to it\n"
                          "  /main               switch to the MAIN chat (asks first; it pollutes main)\n"
                          "  /effort [level]     prompt-text effort control: low, medium, high, max;\n"
                          "                      no arg reports the current level (local, sends nothing)\n"
                          "  Switching re-sends the context packet to the newly selected thread.")
                elif cmd == "/effort":
                    print(handle_effort_command(arg))
                    log({"event": "effort", "arg": arg, "level": load_effort()})
                elif cmd == "/threads":
                    try:
                        rows = t.list_threads()
                    except Exception as e:
                        print(f"[muse-cli-bridge] could not list threads: {e}")
                        continue
                    cur = t.current
                    for r in rows:
                        is_main_row = str(r.get("title", "")).lower() == "main chat"
                        mark = "*" if r.get("session_id") == cur or (cur == MAIN_THREAD and is_main_row) else " "
                        print(f" {mark} {r.get('session_id')}  {r.get('title') or '(untitled)'}"
                              + (f"  [{r.get('updated')}]" if r.get("updated") else ""))
                    print("  (the main chat is reachable with /main)")
                    log({"event": "threads_listed", "count": len(rows)})
                elif cmd == "/new":
                    title = arg or CHAT_TITLE
                    try:
                        new_tid = t.start_thread(title)
                    except Exception as e:
                        print(f"[muse-cli-bridge] could not start a side chat: {e}")
                        continue
                    do_switch(new_tid, title)
                elif cmd == "/switch":
                    if not arg:
                        print("usage: /switch <id-or-name> (see /threads)")
                        continue
                    try:
                        rows = t.list_threads()
                    except Exception as e:
                        print(f"[muse-cli-bridge] could not list threads: {e}")
                        continue
                    r = resolve_thread(arg, rows)
                    if r is None:
                        print(f"[muse-cli-bridge] no side chat matching {arg!r}; try /threads")
                        continue
                    do_switch(r["session_id"], r.get("title") or r["session_id"])
                elif cmd == "/main":
                    print("[muse-cli-bridge] WARNING: /main switches this terminal into your MAIN chat. "
                          "Everything sent from here lands in main and pollutes it; the dedicated "
                          "side chats exist to avoid exactly that.")
                    ans = input("[muse-cli-bridge] switch to the MAIN chat? [y/N] ").strip().lower()
                    if ans == "y":
                        do_switch(MAIN_THREAD, "Main chat")
                    else:
                        print("[muse-cli-bridge] /main cancelled; still on the current side chat.")
                        log({"event": "main_switch_declined"})
                else:
                    print(f"[muse-cli-bridge] unknown command {cmd}; try /help")
                continue
            converse(line, interactive=True)

if __name__ == "__main__":
    main()
