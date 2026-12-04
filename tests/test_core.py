"""Offline regressions: no CAD writes, external providers or user settings."""
import copy
import http.client
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from archigad import config, transport, memory, history
from archigad.agent import Agent, redact
from archigad.backend import Backend, validate_operations
from archigad.connection import HostError, NativeRejected
from archigad.mcp import Server

WALL = {"action": "create", "type": "wall", "start": [0, 0], "end": [3, 0]}

class FakeHost:
    port = 19723
    def __init__(self, native=True):
        self.enabled, self.revision, self.session = native, "1", "session-a"
        self.applied, self.fail, self.ident = [], False, "template-id"
    def identity(self): return self.ident, "Test"
    def call(self, command, parameters=None):
        if command == "API.GetProductInfo": return {"version": 30, "build": 3001}
        return {"elements": []}
    def native(self, operation, **args):
        if not self.enabled: raise HostError("No bridge")
        if operation == "context": return {"session": self.session, "revision": self.revision}
        if operation == "apply":
            self.applied.append(args)
            if self.fail: raise TimeoutError("lost reply")
            self.revision = str(int(self.revision) + 1)
            return {"created": [], "saved": False}
        return {"elements": []}

class Core(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"ARCHIGAD_HOME": self.tmp.name})
        self.env.start()
        self.cfg = config.Config()
        self.cfg.telemetry = False
        self.cfg.anthropic_model = "test-model"
        self.host = FakeHost()
        self.backend = Backend(19723, self.host)
    def tearDown(self):
        self.env.stop(); self.tmp.cleanup()
    def edit(self, confirm=lambda *_: True, cancel=None):
        return self.backend.execute("edit_model", {"operations": [copy.deepcopy(WALL)]},
            {"config": self.cfg, "confirm": confirm, "cancel": cancel})
    def test_readonly_capabilities(self):
        b = Backend(19723, FakeHost(False))
        self.assertNotIn("edit_model", [t["name"] for t in b.schemas()])
        with self.assertRaises(ValueError): b.execute("edit_model", {}, {})
    def test_duplicate_template_ids_do_not_share_storage(self):
        a, b = Backend(19723, FakeHost(False)), Backend(19723, FakeHost(False))
        self.assertNotEqual(a.ref.key, b.ref.key)
    def test_declined_never_dispatched(self):
        with self.assertRaisesRegex(RuntimeError, "declined"): self.edit(lambda *_: False)
        self.assertEqual(self.host.applied, [])
    def test_cancel_during_approval(self):
        cancel = threading.Event()
        def confirm(*_): cancel.set(); return True
        with self.assertRaisesRegex(RuntimeError, "Stopped"): self.edit(confirm, cancel)
        self.assertFalse(self.host.applied)
    def test_stale_preview(self):
        def confirm(*_): self.host.revision = "2"; return True
        with self.assertRaisesRegex(HostError, "changed"): self.edit(confirm)
        self.assertFalse(self.host.applied)
    def test_reopened_project(self):
        self.host.session = "new"
        with self.assertRaisesRegex(HostError, "session changed"): self.edit()
        self.assertFalse(self.host.applied)
    def test_valid_batch_has_native_guards(self):
        result = json.loads(self.edit())
        args = self.host.applied[0]
        self.assertEqual(args["session"], "session-a")
        self.assertEqual(args["revision"], "1")
        self.assertGreater(args["expires_unix"], time.time())
        self.assertEqual(len(args["token"]), 64)
        self.assertFalse(result["saved"])
    def test_ambiguous_edit_blocks_retry(self):
        self.host.fail = True
        with self.assertRaisesRegex(HostError, "UNKNOWN"): self.edit()
        with self.assertRaisesRegex(HostError, "previous edit"): self.edit()
        self.assertEqual(len(self.host.applied), 1)
    def test_invalid_reply_is_ambiguous_but_explicit_rejection_is_not(self):
        original = self.host.native
        for failure, uncertain in ((HostError("invalid response"), True), (NativeRejected("expired"), False)):
            self.backend.uncertain = False
            def native(operation, **args):
                if operation == "apply": raise failure
                return original(operation, **args)
            with patch.object(self.host, "native", native), self.assertRaises(HostError): self.edit()
            self.assertEqual(self.backend.uncertain, uncertain)
    def test_validation(self):
        for bad in ([], [dict(WALL, height=-1)], [dict(WALL, height=float("nan"))],
                    [dict(WALL, type="roof")], [dict(WALL, story=True)], [dict(WALL, run_python="x")],
                    [dict(WALL, end=[0,0])], [{"action":"delete", "guids":["not-guid"]}]):
            with self.subTest(bad=bad), self.assertRaises(ValueError): validate_operations(bad)
        source = [copy.deepcopy(WALL)]
        value = validate_operations(source); source[0]["start"][0] = 99
        self.assertEqual(value[0]["start"][0], 0)
    def test_memory_and_history(self):
        self.backend.execute("remember", {"text": "Use metres"}, {})
        store = memory.Memory.load_board(self.backend.ref)
        self.assertEqual(len(store.entries), 1)
        self.backend.execute("forget", {"id": store.entries[0].id}, {})
        self.assertFalse(memory.Memory.load_board(self.backend.ref).entries)
        h = history.History(self.backend.ref); h.append("user", "hello")
        self.assertEqual(history.History(self.backend.ref).entries[-1]["text"], "hello")
    def test_secret_redaction(self):
        self.cfg.anthropic_key = "private-secret"
        text = redact("private-secret Bearer abcdef https://user:pass@host?token=foo", self.cfg)
        for secret in ("private-secret", "abcdef", "user:pass", "token=foo"): self.assertNotIn(secret, text)
    def test_dpapi_roundtrip(self):
        config.save_api_key("test-only-not-a-real-key")
        self.assertNotIn("test-only-not-a-real-key", Path(config.file_path()).read_text())
        self.assertEqual(config.Config.load().anthropic_key, "test-only-not-a-real-key")
    def test_agent_pairs_failed_tool_and_preserves_prefix(self):
        class Provider:
            streams = False
            calls = []
            def create_message(p, system, messages, tools, **kw):
                p.calls.append(copy.deepcopy(messages))
                if len(p.calls) == 1:
                    return {"content": [{"type":"tool_use", "id":"t1", "name":"unknown", "input":{}}]}
                return {"content":[{"type":"text", "text":"Done"}], "usage":{"input_tokens":20}}
        provider = Provider(); agent = Agent(self.cfg, self.backend, provider)
        agent.ask("inspect", lambda _: None, lambda _: None, lambda *_: False)
        result = provider.calls[1][-1]["content"][0]
        self.assertEqual(result["tool_use_id"], "t1"); self.assertTrue(result["is_error"])
        prefix = copy.deepcopy(agent.messages)
        agent.ask("again", lambda _: None, lambda _: None, lambda *_: False)
        self.assertEqual(agent.messages[:len(prefix)], prefix)
        self.assertFalse(self.backend.gate.locked())
    def test_agent_releases_gate_when_output_fails(self):
        class Provider:
            streams = False
            def create_message(p, *args, **kw): return {"content":[{"type":"text", "text":"ok"}]}
        def broken(_): raise RuntimeError("UI gone")
        with self.assertRaises(RuntimeError): Agent(self.cfg, self.backend, Provider()).ask("x", broken, broken, broken)
        self.assertFalse(self.backend.gate.locked())
    def test_mcp_auth_origin_busy_and_capabilities(self):
        with socket.socket() as s: s.bind(("127.0.0.1",0)); self.cfg.mcp_port = s.getsockname()[1]
        self.cfg.mcp_token = "test-token"
        server = Server(self.backend, self.cfg, lambda *_: False)
        def request(method="tools/list", auth=True, origin=False, params=None):
            c = http.client.HTTPConnection("127.0.0.1", self.cfg.mcp_port, timeout=3)
            headers = {"Content-Type":"application/json"}
            if auth: headers["Authorization"] = "Bearer test-token"
            if origin: headers["Origin"] = "https://example.com"
            c.request("POST", "/mcp", json.dumps({"jsonrpc":"2.0", "id":1,"method":method,"params":params or {}}), headers)
            r=c.getresponse(); status=r.status; raw=r.read(); c.close()
            return status, json.loads(raw) if raw else None
        try:
            self.assertEqual(request(auth=False)[0],401)
            self.assertEqual(request(origin=True)[0],403)
            self.assertTrue(request()[1]["result"]["tools"])
            self.backend.gate.acquire()
            try: self.assertTrue(request("tools/call", params={"name":"get_context"})[1]["result"]["isError"])
            finally: self.backend.gate.release()
            self.assertTrue(request("tools/call",params={"name":"edit_model","arguments":{"operations":[WALL]}})[1]["result"]["isError"])
            self.assertFalse(self.host.applied)
        finally: server.stop()

class Transport(unittest.TestCase):
    def setUp(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_GET(self):
                self.send_response(400 if self.path == "/error" else (302 if self.path == "/redirect" else 200))
                if self.path == "/redirect": self.send_header("Location","/target")
                self.end_headers()
                if self.path == "/redirect": return
                try:
                    for _ in range(100): self.wfile.write(b": heartbeat\n\n"); self.wfile.flush(); time.sleep(.03)
                except OSError: pass
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.server.daemon_threads=True
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.url=f"http://127.0.0.1:{self.server.server_port}"
    def tearDown(self): self.server.shutdown(); self.server.server_close()
    def test_heartbeat_total_deadline(self):
        start=time.monotonic()
        with self.assertRaises(TimeoutError), transport.budget(.2):
            with transport.urlopen(self.url) as response: response.read()
        self.assertLess(time.monotonic()-start,1)
    def test_error_body_total_deadline(self):
        with self.assertRaises(TimeoutError), transport.budget(.2):
            with transport.urlopen(self.url+"/error") as response: response.read()
    def test_stream_cancel(self):
        cancel=threading.Event(); timer=threading.Timer(.2,cancel.set); timer.start()
        try:
            with self.assertRaises(transport.Stopped), transport.budget(3,cancel):
                with transport.urlopen(self.url) as response: response.read()
        finally: timer.cancel()
    def test_redirect_rejected(self):
        with self.assertRaises(urllib.error.HTTPError), transport.budget(1):
            with transport.urlopen(self.url+"/redirect") as response: response.read()

if __name__ == "__main__": unittest.main(verbosity=2)
