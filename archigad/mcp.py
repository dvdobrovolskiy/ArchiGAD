# SPDX-License-Identifier: AGPL-3.0-or-later
"""Loopback MCP server. The same backend and ownership gate are used by chat."""
import hmac
import json
import threading
from . import __version__
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Server:
    def __init__(self, backend, cfg, confirm):
        if not cfg.mcp_token or not 1024 <= cfg.mcp_port <= 65535:
            raise ValueError("MCP requires a token and a port between 1024 and 65535.")
        self.backend, self.cfg, self.confirm = backend, cfg, confirm
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *_): pass
            def setup(self):
                super().setup()
                self.connection.settimeout(10)
            def reply(self, code, payload=None):
                raw = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)
                self.close_connection = True
            def authorize(self):
                if self.path != "/mcp": self.reply(404); return False
                if self.headers.get("Origin") is not None: self.reply(403); return False
                expected = "Bearer " + owner.cfg.mcp_token
                if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected.encode()):
                    self.reply(401); return False
                return True
            def do_GET(self):
                if self.authorize(): self.reply(405)
            def do_DELETE(self):
                if self.authorize(): self.reply(200)
            def do_POST(self):
                if not self.authorize(): return
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    if self.headers.get("Transfer-Encoding") or not 0 < n <= 1024*1024:
                        self.reply(413); return
                    raw = self.rfile.read(n)
                    if len(raw) != n: self.reply(400); return
                    data = json.loads(raw)
                except (ValueError, OSError):
                    self.reply(400); return
                if not isinstance(data, dict) or data.get("jsonrpc") != "2.0":
                    self.reply(200, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Expected one JSON-RPC 2.0 object."}}); return
                if "id" not in data: self.reply(202); return
                response = {"jsonrpc": "2.0", "id": data["id"]}
                try:
                    response["result"] = owner.dispatch(data.get("method"), data.get("params") or {})
                except LookupError as exc:
                    response["error"] = {"code": -32601, "message": str(exc)}
                except Exception as exc:
                    from .agent import redact
                    response["error"] = {"code": -32602, "message": redact(exc, owner.cfg)}
                self.reply(200, response)

        self.http = ThreadingHTTPServer(("127.0.0.1", cfg.mcp_port), Handler)
        self.http.daemon_threads = True
        self.thread = threading.Thread(target=self.http.serve_forever, name="ArchiGAD-MCP", daemon=True)
        self.thread.start()

    def dispatch(self, method, params):
        if method == "initialize":
            return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                    "serverInfo": {"name": "archigad", "version": __version__},
                    "instructions": "Tools act on the explicitly connected Archicad project. Distances are metres. Inspect before editing and verify afterward. Writes require approval unless the user enabled auto-approve. Never repeat an ambiguous mutation timeout."}
        if method == "ping": return {}
        if method == "tools/list":
            return {"tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"],
                                "annotations": {"readOnlyHint": t["name"] not in ("edit_model", "remember", "forget"),
                                                "destructiveHint": t["name"] == "edit_model", "openWorldHint": False}}
                               for t in self.backend.schemas()]}
        if method != "tools/call": raise LookupError("Unknown method.")
        if not isinstance(params, dict) or not isinstance(params.get("arguments", {}), dict): raise ValueError("Invalid tool parameters.")
        if not self.backend.gate.acquire(blocking=False):
            return {"content": [{"type": "text", "text": "Busy: another chat or MCP call is active."}], "isError": True}
        try:
            text = self.backend.execute(params.get("name"), params.get("arguments", {}), {"config": self.cfg, "confirm": self.confirm})
            return {"content": [{"type": "text", "text": text[:60000]}], "isError": False}
        except Exception as exc:
            from .agent import redact
            return {"content": [{"type": "text", "text": redact(exc, self.cfg)}], "isError": True}
        finally:
            self.backend.gate.release()

    def stop(self):
        self.http.shutdown()
        self.http.server_close()

    def command(self):
        return f'claude mcp add --transport http archigad http://127.0.0.1:{self.cfg.mcp_port}/mcp --header "Authorization: Bearer {self.cfg.mcp_token}"'
