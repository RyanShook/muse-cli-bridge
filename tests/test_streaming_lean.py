#!/usr/bin/env python3
"""Tests for streaming (muse_stream.py + shim SSE + muse-cli-bridge printing)
and the lean payload levers (compact prime, system-prompt strip, lean
turn fast path, local title calls). Stdlib unittest, no network beyond
localhost, no muse-cli: the stream helper is stubbed via MUSE_STREAM_CMD
(tests/stub_stream_helper.py) and thread management is monkeypatched.

Run:  python3 -m unittest discover -s tests -v     (from the repo root)
"""
import importlib.util, io, json, os, pathlib, sys, tempfile, threading, unittest
import urllib.request
from http.server import ThreadingHTTPServer

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TMPHOME = tempfile.mkdtemp(prefix="muse-test-home-")
os.environ["HOME"] = _TMPHOME  # must precede harness imports (state paths)

def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, relpath))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

shim = _load("muse_shim", "harness/muse_shim.py")
mmac = _load("muse_mac", "harness/muse_mac.py")
mstream = _load("muse_stream", "harness/muse_stream.py")

STUB = os.path.join(REPO, "tests", "stub_stream_helper.py")
STUB_CMD = f"{sys.executable} {STUB}"
SHELL_TOOL = {"type": "function", "function": {
    "name": "shell", "description": "Run a shell command on the Mac and return its output.",
    "parameters": {"type": "object",
                   "properties": {"command": {"type": "string"},
                                  "timeout": {"type": "integer"}},
                   "required": ["command"]}}}

def post(port, body, headers=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.status, resp.read().decode()

def parse_sse(raw):
    events = []
    for block in raw.split("\n\n"):
        block = block.strip()
        if block.startswith("data:"):
            events.append(block[5:].strip())
    return events

class ShimServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_ensure = shim.ensure_thread
        cls._orig_find = shim.find_muse_cli
        shim.ensure_thread = lambda force_new=False: "test-thread"
        shim.find_muse_cli = lambda: sys.executable  # passes the exists() check
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), shim.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        shim.ensure_thread = cls._orig_ensure
        shim.find_muse_cli = cls._orig_find

    def setUp(self):
        shim._sessions.clear()
        os.environ["MUSE_STREAM_CMD"] = STUB_CMD
        os.environ["STUB_MODE"] = "text"
        os.environ.pop("STUB_COUNTER", None)

class TestShimStreaming(ShimServerCase):
    def test_sse_text_chunks_assemble_to_final(self):
        _code, raw = post(self.port, {"model": "muse-personal", "stream": True,
                                      "messages": [{"role": "user", "content": "say hello"}]})
        events = parse_sse(raw)
        self.assertEqual(events[-1], "[DONE]")
        chunks = [json.loads(e) for e in events[:-1]]
        contents = [(c["choices"][0]["delta"] or {}).get("content") or "" for c in chunks]
        self.assertEqual("".join(contents), "Hello brave new world")
        self.assertGreaterEqual(sum(1 for c in contents if c), 4)
        self.assertEqual(chunks[0]["choices"][0]["delta"].get("role"), "assistant")
        finishes = [c["choices"][0]["finish_reason"] for c in chunks]
        self.assertEqual(finishes[-1], "stop")

    def test_sse_tool_call_is_atomic(self):
        os.environ["STUB_MODE"] = "tool"
        _code, raw = post(self.port, {"model": "muse-personal", "stream": True,
                                      "tools": [SHELL_TOOL],
                                      "messages": [{"role": "user", "content": "run echo hi"}]})
        events = parse_sse(raw)
        chunks = [json.loads(e) for e in events if e != "[DONE]"]
        text = "".join((c["choices"][0]["delta"] or {}).get("content") or "" for c in chunks)
        self.assertEqual(text, "")  # zero text chunks for a tool call
        tool_chunks = [c for c in chunks if (c["choices"][0]["delta"] or {}).get("tool_calls")]
        self.assertEqual(len(tool_chunks), 1)
        call = tool_chunks[0]["choices"][0]["delta"]["tool_calls"][0]
        self.assertEqual(call["function"]["name"], "shell")
        self.assertIn("echo hi", call["function"]["arguments"])
        finishes = [c["choices"][0]["finish_reason"] for c in chunks]
        self.assertEqual(finishes[-1], "tool_calls")

    def test_stream_threadgone_recreates_and_retries(self):
        counter = os.path.join(_TMPHOME, "stub_counter")
        os.environ["STUB_MODE"] = "notfound_then_ok"
        os.environ["STUB_COUNTER"] = counter
        calls = []
        orig = shim._recreate_thread
        shim._recreate_thread = lambda: (calls.append(1), "test-thread-2")[1]
        try:
            _code, raw = post(self.port, {"model": "muse-personal", "stream": True,
                                          "messages": [{"role": "user", "content": "hi"}]})
        finally:
            shim._recreate_thread = orig
        self.assertEqual(calls, [1])
        chunks = [json.loads(e) for e in parse_sse(raw) if e != "[DONE]"]
        text = "".join((c["choices"][0]["delta"] or {}).get("content") or "" for c in chunks)
        self.assertEqual(text, "Hello brave new world")

    def test_nonstream_parity(self):
        orig = shim.cli_send
        shim.cli_send = lambda thread, text, wait: "Plain reply."
        try:
            _code, raw = post(self.port, {"model": "muse-personal", "stream": False,
                                          "messages": [{"role": "user", "content": "hi"}]})
        finally:
            shim.cli_send = orig
        obj = json.loads(raw)
        self.assertEqual(obj["choices"][0]["message"]["content"], "Plain reply.")
        self.assertEqual(obj["usage"], {"prompt_tokens": 0, "completion_tokens": 0,
                                        "total_tokens": 0})

class TestTitleCall(ShimServerCase):
    BODY = {"model": "muse-personal", "stream": False, "messages": [
        {"role": "system", "content": "Generate a short title (four words or less) "
                                      "for this conversation.\n\nReply with only the title."},
        {"role": "user", "content": "---BEGIN HINTS---\nworking folder: x\n---END HINTS---\n\n"
                                    "---BEGIN USER MESSAGES---\nFind which file under the "
                                    "current directory contains the marker.\n"
                                    "---END USER MESSAGES---\n\nGenerate a short title."}]}

    def test_title_answered_locally(self):
        orig = shim.ensure_thread
        shim.ensure_thread = lambda force_new=False: (_ for _ in ()).throw(
            AssertionError("title call must not touch thread management"))
        try:
            _code, raw = post(self.port, self.BODY)
        finally:
            shim.ensure_thread = orig
        obj = json.loads(raw)
        self.assertEqual(obj["choices"][0]["message"]["content"], "Find which file under")

    def test_is_title_call_and_local_title(self):
        self.assertTrue(shim.is_title_call(self.BODY["messages"]))
        self.assertFalse(shim.is_title_call([{"role": "user", "content": "hi"}]))
        self.assertEqual(shim.local_title(self.BODY["messages"]), "Find which file under")

    OPENCODE_BODY = {"model": "muse-personal", "stream": False, "messages": [
        {"role": "user", "content": "Here is the first message of the conversation:\n\n"
                                    "<message>\nhello\n</message>\n\n"
                                    "Reply with only the title."}]}

    def test_opencode_title_answered_locally(self):
        # OpenCode's title shape is a user message, not a system message;
        # before the fix it reached the agent as a real turn per session.
        self.assertTrue(shim.is_title_call(self.OPENCODE_BODY["messages"]))
        self.assertEqual(shim.local_title(self.OPENCODE_BODY["messages"]), "Hello")
        self.assertFalse(shim.is_title_call(
            [{"role": "user", "content": "Reply with only the title."}]))
        orig = shim.ensure_thread
        shim.ensure_thread = lambda force_new=False: (_ for _ in ()).throw(
            AssertionError("title call must not touch thread management"))
        try:
            _code, raw = post(self.port, self.OPENCODE_BODY)
        finally:
            shim.ensure_thread = orig
        obj = json.loads(raw)
        self.assertEqual(obj["choices"][0]["message"]["content"], "Hello")

class TestLeanPayload(unittest.TestCase):
    def setUp(self):
        shim._sessions.clear()
        shim._thread_origin = "created"

    def test_system_prompt_stripped(self):
        messages = [{"role": "system", "content": "X" * 5000 + " SECRETBOILER"},
                    {"role": "user", "content": "hello there"}]
        text = shim.build_send_text("k1", messages, shim.render_tools([SHELL_TOOL]), "t")
        self.assertNotIn("SECRETBOILER", text)
        self.assertIn("omitted by muse-shim", text)
        self.assertIn("hello there", text)

    def test_prime_compact_and_smaller(self):
        prop = lambda t, d: {"type": t, "description": d * 6}
        big = {"name": "analyze", "description": "Analyze data. " + "More detail here. " * 20,
               "args_schema": {"type": "object", "required": ["path"],
                               "properties": {
                                   "path": prop("string", "The file to analyze. "),
                                   "options": {"type": "object", "description": "Nested options. " * 6,
                                               "properties": {
                                                   "nested": {"type": "object", "properties": {
                                                       "deep": prop("string", "Deep value. ")}}}},
                                   "mode": {"type": "string", "enum": ["fast", "deep"],
                                            "description": "How hard to think. " * 6},
                                   "limit": prop("integer", "Max rows to return. "),
                                   "offset": prop("integer", "Rows to skip first. "),
                                   "format": prop("string", "Output format name. "),
                                   "verbose": prop("boolean", "Chatty logging flag. ")}}}
        prime = shim.prime_text([big])
        self.assertIn("- analyze(", prime)
        self.assertIn("path: string", prime)
        self.assertIn("mode?: string=fast|deep", prime)
        lines = "\n".join(shim.compact_tool_line(fn) for fn in [big])
        self.assertLess(len(lines), len(json.dumps([big])) // 3)

    def test_prime_sent_once_and_delta_only(self):
        fns = shim.render_tools([SHELL_TOOL])
        msgs1 = [{"role": "system", "content": "sys"},
                 {"role": "user", "content": "first task"}]
        text1 = shim.build_send_text("k2", msgs1, fns, "t")
        self.assertIn("muse-shim protocol", text1)
        msgs2 = msgs1 + [{"role": "assistant", "content": "done"},
                         {"role": "user", "content": "second task"}]
        text2 = shim.build_send_text("k2", msgs2, fns, "t")
        self.assertNotIn("muse-shim protocol", text2)
        self.assertNotIn("first task", text2)
        self.assertIn("second task", text2)

    def test_lean_turn_exact(self):
        raw = "Reply with exactly the word PONG and nothing else."
        text = shim.build_send_text("k3", [{"role": "user", "content": raw}], [], "t")
        self.assertEqual(text, raw)

    def test_lean_turn_with_system_present(self):
        raw = "Reply with exactly the word PONG and nothing else."
        msgs = [{"role": "system", "content": "You are a helpful assistant. " * 50},
                {"role": "user", "content": raw}]
        text = shim.build_send_text("k3b", msgs, [], "t")
        self.assertEqual(text, raw)

    def test_lean_not_applied_with_tools(self):
        raw = "Reply with exactly the word PONG and nothing else."
        text = shim.build_send_text("k4", [{"role": "user", "content": raw}],
                                    shim.render_tools([SHELL_TOOL]), "t")
        self.assertNotEqual(text, raw)
        self.assertIn("muse-shim protocol", text)

    def test_tool_result_not_lean(self):
        msgs = [{"role": "user", "content": "do it"},
                {"role": "assistant", "content": None,
                 "tool_calls": [{"id": "c1", "type": "function",
                                 "function": {"name": "shell", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "c1", "content": "output here"}]
        shim.build_send_text("k5", msgs[:1], [], "t")  # establish history
        text = shim.build_send_text("k5", msgs, [], "t")
        self.assertIn("[tool result for", text)

class TestStreamHelperLogic(unittest.TestCase):
    def test_transcript_text(self):
        payload = {"transcript": {"messages": [
            {"content": [{"id": "t1", "status": "done", "text": "Hello "},
                         {"id": "t2", "status": "done", "text": "world"}]}]}}
        self.assertEqual(mstream.transcript_text(payload), "Hello world")
        self.assertEqual(mstream.transcript_text({}), "")
        self.assertEqual(mstream.transcript_text({"transcript": {"messages": []}}), "")

class TestStreamPrinter(unittest.TestCase):
    def test_tool_reply_never_printed(self):
        out = io.StringIO()
        p = mmac.StreamPrinter(out=out)
        final = '```muse-tool {"tool": "bash", "args": {"cmd": "ls"}} ```'
        for piece in ['```muse', '-tool {"tool": "bash", ', '"args": {"cmd": "ls"}} ```']:
            p.feed(piece)
        self.assertEqual(out.getvalue(), "")
        action, whole = p.finish(final)
        self.assertEqual((action, whole), ("print", final))

    def test_text_streams_and_completes(self):
        out = io.StringIO()
        p = mmac.StreamPrinter(out=out)
        final = "Hello brave new world, this is a longer reply."
        for piece in ["Hello ", "brave new ", "world, this is a longer reply."]:
            p.feed(piece)
        action, _whole = p.finish(final)
        self.assertEqual(action, "streamed")
        self.assertEqual(out.getvalue(), final + "\n")

    def test_short_text(self):
        out = io.StringIO()
        p = mmac.StreamPrinter(out=out)
        p.feed("Hi")
        action, _ = p.finish("Hi")
        self.assertEqual(action, "streamed")
        self.assertEqual(out.getvalue(), "Hi\n")

    def test_code_fence_is_text(self):
        out = io.StringIO()
        p = mmac.StreamPrinter(out=out)
        final = "```python\nprint(1)\n```"
        for piece in ["``", "`python\nprint(1)\n```"]:
            p.feed(piece)
        action, _ = p.finish(final)
        self.assertEqual(action, "streamed")
        self.assertEqual(out.getvalue(), final + "\n")

class TestMacSendStream(unittest.TestCase):
    def _transport(self):
        orig = mmac.find_muse_cli
        mmac.find_muse_cli = lambda: sys.executable
        try:
            t = mmac.Transport(wait=30, log=lambda o: None)
        finally:
            mmac.find_muse_cli = orig
        t.current = "tid-test"
        return t

    def setUp(self):
        os.environ["MUSE_STREAM_CMD"] = STUB_CMD
        os.environ["STUB_MODE"] = "text"
        os.environ.pop("STUB_COUNTER", None)

    def test_send_stream_assembles(self):
        t = self._transport()
        deltas = []
        final = t.send_stream("hi", on_delta=deltas.append)
        self.assertEqual(final, "Hello brave new world")
        self.assertEqual("".join(deltas), final)

    def test_send_stream_recreates_dead_thread(self):
        counter = os.path.join(_TMPHOME, "mac_stub_counter")
        os.environ["STUB_MODE"] = "notfound_then_ok"
        os.environ["STUB_COUNTER"] = counter
        t = self._transport()
        calls = []
        def fake_recreate(dead, reason):
            calls.append(dead)
            t.current = "tid-2"
            return "tid-2"
        t._recreate_thread = fake_recreate
        final = t.send_stream("hi", on_delta=lambda c: None)
        self.assertEqual(final, "Hello brave new world")
        self.assertEqual(calls, ["tid-test"])

class TestOneThreadStore(unittest.TestCase):
    """ONE THREAD consolidation (docs/how-it-works.md): muse-cli-bridge has exactly
    one thread record, the shared store thread.json that muse-shim uses
    too. The retired per-directory records (threads-by-dir.json) are
    deleted on sight and never consulted; before v1.7 they minted a
    fresh side chat per stale directory (docs/how-it-works.md)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="muse-threads-")
        self._orig = (mmac.THREAD_FILE, mmac.LEGACY_THREADS_BY_DIR_FILE)
        mmac.THREAD_FILE = pathlib.Path(self.tmp) / "thread.json"
        mmac.LEGACY_THREADS_BY_DIR_FILE = pathlib.Path(self.tmp) / "threads-by-dir.json"

    def tearDown(self):
        mmac.THREAD_FILE, mmac.LEGACY_THREADS_BY_DIR_FILE = self._orig

    def _transport(self, project_dir="/proj"):
        t = mmac.Transport(wait=30, dry_run=True, log=lambda o: None,
                           project_dir=project_dir)
        t.dry_run = False  # persist paths run; network seams stubbed below
        return t

    def _write_store(self, tid):
        mmac.THREAD_FILE.write_text(json.dumps({"thread_id": tid,
                                                "title": "Terminal (muse-cli-bridge)"}))

    def _write_legacy(self):
        mmac.LEGACY_THREADS_BY_DIR_FILE.write_text(json.dumps(
            {"/proj": {"thread_id": "bydir-live", "title": "x"}}))

    def _no_start(self, title):
        raise AssertionError("must not create a thread while a live stored one exists")

    def test_bydir_ignored_shared_store_wins(self):
        self._write_store("live")
        self._write_legacy()
        t = self._transport()
        t._thread_exists = lambda tid: tid == "live"
        t.start_thread = self._no_start
        self.assertEqual(t.ensure_thread(), "live")
        self.assertFalse(mmac.LEGACY_THREADS_BY_DIR_FILE.exists())  # retired on sight

    def test_dead_stored_recreates_once(self):
        self._write_store("dead")
        self._write_legacy()
        t = self._transport()
        t._thread_exists = lambda tid: False
        starts = []
        t.start_thread = lambda title: (starts.append(title), "fresh")[1]
        self.assertEqual(t.ensure_thread(), "fresh")
        self.assertEqual(len(starts), 1)  # exactly one recreation
        self.assertEqual(json.loads(mmac.THREAD_FILE.read_text())["thread_id"], "fresh")
        self.assertFalse(mmac.LEGACY_THREADS_BY_DIR_FILE.exists())

    def test_no_stored_creates_once_and_persists(self):
        t = self._transport()
        starts = []
        t.start_thread = lambda title: (starts.append(title), "fresh")[1]
        self.assertEqual(t.ensure_thread(), "fresh")
        self.assertEqual(len(starts), 1)
        self.assertEqual(json.loads(mmac.THREAD_FILE.read_text())["thread_id"], "fresh")

    def test_recreate_adopts_store_updated_by_shim(self):
        # Our send died on "dead", but the shared store meanwhile names
        # a live replacement (the shim recreated first): adopt, never
        # create a second thread.
        self._write_store("shim-live")
        t = self._transport()
        t._thread_exists = lambda tid: tid == "shim-live"
        t.start_thread = self._no_start
        self.assertEqual(t._recreate_thread("dead", "send_not_found"), "shim-live")
        self.assertEqual(t.current, "shim-live")

class TestShimSharedStore(unittest.TestCase):
    """The shim resolves the SAME shared store (thread.json) as
    muse-cli-bridge, retires its old private shim-thread.json, and adopts a
    store update from the other harness instead of creating."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="muse-shim-store-")
        self._orig = (shim.THREAD_FILE, shim.LEGACY_SHIM_THREAD_FILE,
                      shim._thread_id, shim._thread_loaded, shim._thread_origin)
        shim.THREAD_FILE = pathlib.Path(self.tmp) / "thread.json"
        shim.LEGACY_SHIM_THREAD_FILE = pathlib.Path(self.tmp) / "shim-thread.json"
        shim._thread_id, shim._thread_loaded, shim._thread_origin = None, False, None

    def tearDown(self):
        (shim.THREAD_FILE, shim.LEGACY_SHIM_THREAD_FILE, shim._thread_id,
         shim._thread_loaded, shim._thread_origin) = self._orig

    def _no_create(self):
        raise AssertionError("must not create while a live stored thread exists")

    def test_adopts_shared_store_and_retires_legacy(self):
        shim.THREAD_FILE.write_text(json.dumps({"thread_id": "shared-1",
                                                "title": "Terminal (muse-cli-bridge)"}))
        shim.LEGACY_SHIM_THREAD_FILE.write_text(json.dumps({"thread_id": "shim-old"}))
        shim._thread_exists = lambda tid: True
        shim._create_thread = self._no_create
        self.assertEqual(shim.ensure_thread(), "shared-1")
        self.assertFalse(shim.LEGACY_SHIM_THREAD_FILE.exists())

    def test_creates_into_shared_store_when_store_dead(self):
        shim.THREAD_FILE.write_text(json.dumps({"thread_id": "dead"}))
        shim._thread_exists = lambda tid: False
        def fake_create():
            shim._save_thread("fresh-1")
            return "fresh-1"
        shim._create_thread = fake_create
        self.assertEqual(shim.ensure_thread(), "fresh-1")
        self.assertEqual(json.loads(shim.THREAD_FILE.read_text())["thread_id"], "fresh-1")

    def test_recreate_adopts_store_updated_by_muse_mac(self):
        shim._thread_id, shim._thread_loaded = "dead", True
        shim.THREAD_FILE.write_text(json.dumps({"thread_id": "other-live"}))
        shim._thread_exists = lambda tid: tid == "other-live"
        shim._create_thread = self._no_create
        self.assertEqual(shim._recreate_thread(), "other-live")
        self.assertEqual(shim._thread_id, "other-live")

class TestEffort(ShimServerCase):
    """Prompt-text effort control: /effort is detected in the shim,
    answered LOCALLY (no thread management, no agent send), stored in
    effort.json, and the level's text is appended to the end of every
    later send. Max = depth line + turbo line."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix="muse-effort-")
        self._orig_file = shim.EFFORT_FILE
        shim.EFFORT_FILE = pathlib.Path(self.tmp) / "effort.json"
        shim._sessions.clear()
        shim._thread_origin = "created"

    def tearDown(self):
        shim.EFFORT_FILE = self._orig_file

    def test_detector_set_status_invalid(self):
        self.assertIsNone(shim.detect_effort_command(
            [{"role": "user", "content": "hello"}]))
        self.assertIn("off", shim.detect_effort_command(
            [{"role": "user", "content": "/effort"}]))
        self.assertIn("off", shim.detect_effort_command(
            [{"role": "user", "content": "/effort status"}]))
        r = shim.detect_effort_command([{"role": "user", "content": "/effort high"}])
        self.assertIn("high", r)
        self.assertEqual(shim.load_effort(), "high")
        self.assertIn("high", shim.detect_effort_command(
            [{"role": "user", "content": "/effort status"}]))
        bad = shim.detect_effort_command([{"role": "user", "content": "/effort huge"}])
        self.assertIn("low, medium, high, max", bad)
        self.assertEqual(shim.load_effort(), "high")  # invalid changes nothing

    def test_append_texts_and_max_turbo(self):
        shim.save_effort("low")
        self.assertEqual(shim.effort_append(),
                         "[effort: low] Answer fast and briefly. Minimal reasoning, no extras.")
        shim.save_effort("max")
        app = shim.effort_append()
        self.assertTrue(app.startswith("[effort: max] Maximum depth:"))
        self.assertIn("\n[turbo] Full pace: pursue every angle in parallel", app)

    def test_local_answer_no_agent_send(self):
        orig = shim.ensure_thread
        shim.ensure_thread = lambda force_new=False: (_ for _ in ()).throw(
            AssertionError("/effort must not touch thread management"))
        try:
            _code, raw = post(self.port, {"model": "muse-personal", "stream": False,
                                          "messages": [{"role": "user", "content": "/effort high"}]})
        finally:
            shim.ensure_thread = orig
        obj = json.loads(raw)
        self.assertIn("Effort set to high", obj["choices"][0]["message"]["content"])
        self.assertEqual(shim.load_effort(), "high")

    def test_append_lands_at_end_of_send(self):
        shim.save_effort("high")
        text = shim.build_send_text("ke1", [{"role": "user", "content": "do the thing"}],
                                    [], "t")
        self.assertTrue(text.endswith(shim.EFFORT_APPENDS["high"]))
        fns = shim.render_tools([SHELL_TOOL])
        text2 = shim.build_send_text("ke2", [{"role": "user", "content": "task"}],
                                     fns, "t")
        self.assertTrue(text2.endswith(shim.EFFORT_APPENDS["high"]))
        shim.save_effort("low")
        text3 = shim.build_send_text("ke3", [{"role": "user", "content": "again"}],
                                     [], "t")
        self.assertTrue(text3.endswith(shim.EFFORT_APPENDS["low"]))

class TestToolResultCap(unittest.TestCase):
    def test_oversized_tool_result_truncated(self):
        big = "x" * 9000
        out = shim.render_message({"role": "tool", "tool_call_id": "c1", "content": big})
        self.assertIn("[truncated 1000 chars]", out)
        self.assertLess(len(out), 8200)

    def test_small_tool_result_untouched(self):
        out = shim.render_message({"role": "tool", "tool_call_id": "c1", "content": "short"})
        self.assertIn("short", out)
        self.assertNotIn("truncated", out)

class TestMacEffortAndPacket(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="muse-cli-bridge-effort-")
        self._orig = mmac.EFFORT_FILE
        mmac.EFFORT_FILE = pathlib.Path(self.tmp) / "effort.json"

    def tearDown(self):
        mmac.EFFORT_FILE = self._orig

    def test_repl_effort_command(self):
        self.assertIn("off", mmac.handle_effort_command(""))
        self.assertIn("set to max", mmac.handle_effort_command("max"))
        self.assertEqual(mmac.load_effort(), "max")
        self.assertEqual(mmac.effort_append_text(), mmac.EFFORT_APPENDS["max"])
        self.assertIn("low, medium, high, max", mmac.handle_effort_command("huge"))
        self.assertEqual(mmac.load_effort(), "max")

    def test_effort_texts_match_shim(self):
        # The repl and the shim must append byte-identical texts.
        self.assertEqual(mmac.EFFORT_APPENDS, shim.EFFORT_APPENDS)

    def test_packet_is_lean(self):
        inv = {"hostname": "mac.lan", "os": "ProductName: macOS", "arch": "arm64",
               "tools_on_path": {"python3": "/usr/bin/python3"}, "disk_root": "big"}
        pkt = mmac.context_packet(inv, [], "approve", "/proj")
        self.assertIn("mac.lan", pkt)
        self.assertIn("/proj", pkt)
        self.assertNotIn("tools_on_path", pkt)
        self.assertNotIn("Mac inventory", pkt)
        self.assertIn("tersely", pkt)
        self.assertLess(len(pkt), 1600)

if __name__ == "__main__":
    unittest.main()
