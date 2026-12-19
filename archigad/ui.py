# SPDX-License-Identifier: AGPL-3.0-or-later
"""Standard-library desktop companion; network/model work stays off the Tk thread."""
import base64
import json
import mimetypes
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from . import client, config, family_telemetry, history, memory, metrics, mcp
from .agent import Agent, redact
from .backend import Backend
from .connection import discover


class Window:
    def __init__(self, root, port=None):
        self.root, self.backend, self.agent, self.server = root, None, None, None
        self.cfg = config.Config.load()
        family_telemetry.session(self.cfg)
        self.busy = False
        self.jobs = queue.Queue()
        self.closing = threading.Event()
        self.attachments = []
        root.title("ArchiGAD — AI assistant for Archicad")
        root.geometry("820x820")
        root.minsize(680, 620)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background="#f3f5f7")
        style.configure("TLabel", background="#f3f5f7", foreground="#172535", font=("Segoe UI", 10))
        style.configure("TButton", font=("Segoe UI", 10), padding=(10, 6))
        style.configure("Accent.TButton", background="#137f7b", foreground="white")
        frame = ttk.Frame(root, padding=14)
        frame.pack(fill="both", expand=True)
        heading = ttk.Frame(frame); heading.pack(fill="x")
        ttk.Label(heading, text="ArchiGAD", font=("Segoe UI", 22, "bold")).pack(side="left")
        ttk.Label(heading, text="AI assistant for your live Archicad model").pack(side="left", padx=14)
        connect = ttk.Frame(frame); connect.pack(fill="x", pady=(12, 8))
        ttk.Label(connect, text="Archicad port").pack(side="left")
        self.port = tk.StringVar(value=str(port or ""))
        self.ports = ttk.Combobox(connect, textvariable=self.port, width=10, state="readonly")
        self.ports.pack(side="left", padx=7)
        self.refresh_button = ttk.Button(connect, text="Find", command=self.find); self.refresh_button.pack(side="left")
        self.connect_button = ttk.Button(connect, text="Reconnect", command=self.connect); self.connect_button.pack(side="left", padx=5)
        self.status = tk.StringVar(value="Finding open Archicad projects…")
        ttk.Label(frame, textvariable=self.status, wraplength=740).pack(fill="x", pady=(0, 8))
        bar = ttk.Frame(frame); bar.pack(fill="x", pady=(0, 8))
        self.controls = []
        for label, action in (("Settings", self.settings), ("Memory", self.show_memory), ("MCP connection", self.show_mcp), ("New chat", self.reset), ("Inspect model", self.inspect)):
            b = ttk.Button(bar, text=label, command=action); b.pack(side="left", padx=(0, 5)); self.controls.append(b)
        self.chat = tk.Text(frame, wrap="word", bg="#ffffff", fg="#172535", relief="flat", padx=14, pady=12, font=("Segoe UI", 11), state="disabled")
        self.chat.pack(fill="both", expand=True)
        self.chat.tag_configure("user", foreground="#087e80", font=("Segoe UI", 11, "bold"))
        self.chat.tag_configure("system", foreground="#64748b")
        self.chat.tag_configure("error", foreground="#b42318")
        self.input = tk.Text(frame, height=4, wrap="word", font=("Segoe UI", 11), relief="solid", bd=1, padx=10, pady=8)
        self.input.pack(fill="x", pady=(10, 6))
        self.input.bind("<Control-Return>", lambda _: (self.send(), "break")[-1])
        bottom = ttk.Frame(frame); bottom.pack(fill="x")
        self.attach_button = ttk.Button(bottom, text="Attach image / PDF", command=self.attach); self.attach_button.pack(side="left")
        self.attached = tk.StringVar(value="Ctrl+Enter to send")
        ttk.Label(bottom, textvariable=self.attached).pack(side="left", padx=8)
        self.stop_button = ttk.Button(bottom, text="Stop", command=self.stop, state="disabled"); self.stop_button.pack(side="right", padx=5)
        self.send_button = ttk.Button(bottom, text="Send", style="Accent.TButton", command=self.send); self.send_button.pack(side="right")
        self.append("Welcome. Choose an Archicad connection, then use Inspect model to check it without an API key.\nSet up your provider in Settings or import your existing GAD settings.\n\n", "system")
        if self.cfg.telemetry:
            self.append("Anonymous usage and error statistics are on. You can turn them off in Settings.\n", "system")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(50, self.pump)
        self.find(auto_port=port)

    def pump(self):
        while True:
            try: fn, args = self.jobs.get_nowait()
            except queue.Empty: break
            if not self.closing.is_set(): fn(*args)
        if not self.closing.is_set(): self.root.after(50, self.pump)

    def post(self, fn, *args): self.jobs.put((fn, args))

    def append(self, text, tag=None):
        self.chat.configure(state="normal")
        self.chat.insert("end", text, tag or ())
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def available(self):
        if self.busy or (self.backend and self.backend.gate.locked()):
            self.status.set("Wait for the active chat or MCP call to finish.")
            return False
        return True

    def busy_state(self, value):
        self.busy = value
        for widget in self.controls + [self.send_button, self.connect_button, self.refresh_button, self.attach_button]:
            widget.configure(state="disabled" if value else "normal")
        self.stop_button.configure(state="normal" if value and self.agent else "disabled")

    def background(self, fn, success):
        self.busy_state(True)
        def work():
            try: result = fn()
            except Exception as exc: self.post(self.fail, str(exc))
            else: self.post(success, result)
            finally: self.post(self.busy_state, False)
        threading.Thread(target=work, name="ArchiGAD-worker", daemon=True).start()

    def fail(self, error):
        safe = redact(error, self.cfg)
        self.status.set(safe[:180])
        self.append("\n" + safe + "\n", "error")

    def find(self, auto_port=None):
        if not self.available(): return
        def found(items):
            values = [str(x["port"]) for x in items]
            self.ports.configure(values=values)
            if auto_port and str(auto_port) in values:
                self.port.set(str(auto_port)); self.root.after(100, self.connect)
            elif len(values) == 1:
                self.port.set(values[0]); self.root.after(100, self.connect)
            else:
                self.status.set("Choose the intended port and click Reconnect." if values else "Open a project in Archicad, then click Find.")
        self.background(discover, found)

    def connect(self):
        if not self.available(): return
        if not self.port.get(): self.status.set("Choose an Archicad port first."); return
        old = self.backend
        if old and not old.gate.acquire(False): return
        # Stop accepting external calls before replacing the connection.
        if self.server: self.server.stop(); self.server = None
        def connected(backend):
            self.backend = backend
            self.agent = Agent(self.cfg, backend)
            self.append(f"\nConnected: {backend.ref.title} — port {backend.connection.port}. " +
                        ("Native editing available.\n" if backend.native_info else "Read-only mode; native ArchiGAD.apx is not loaded.\n"), "system")
            for row in history.History(backend.ref).entries[-12:]:
                self.append(f"{row['role']}: {row['text']}\n", "system")
            self.status.set(f"{backend.ref.title} · Archicad {backend.product['version']} · " + ("native bridge connected" if backend.native_info else "read-only connection"))
            self.apply_mcp()
        port = int(self.port.get())
        def load():
            try: return Backend(port)
            finally:
                if old: old.gate.release()
        self.background(load, connected)

    def inspect(self):
        if not self.available() or not self.backend: return
        def read():
            if not self.backend.gate.acquire(False): raise RuntimeError("An MCP call is active.")
            try: return self.backend.context_text()
            finally: self.backend.gate.release()
        self.background(read, lambda result: self.append("\nModel context\n" + json.dumps(json.loads(result), indent=2, ensure_ascii=False) + "\n", "system"))

    def stop(self):
        if self.agent: self.agent.stop()
        self.status.set("Stopping… completed model edits remain; native work already executing must finish.")

    def send(self):
        if not self.available(): return
        if not self.backend: self.status.set("Connect to Archicad first."); return
        if not self.cfg.model or (not self.cfg.has_api_key and not self.cfg.is_openai): self.settings(); return
        prompt = self.input.get("1.0", "end").strip()
        if not prompt: return
        self.input.delete("1.0", "end")
        attached, self.attachments = self.attachments, []
        self.attached.set("Ctrl+Enter to send")
        self.append("\nYou\n" + prompt + "\n\nArchiGAD\n", "user")
        self.agent.cancel.clear()
        self.background(lambda: self.agent.ask(prompt, lambda text: self.post(self.append, text),
                        lambda text: self.post(self.status.set, text), self.confirm, attached),
                        lambda _: self.status.set("Ready" + (" · " + metrics.spend_summary() if metrics.spend_summary() else "")))

    def confirm(self, title, text):
        done = threading.Event()
        answer = {"yes": False, "expired": False}
        def show():
            if answer["expired"] or self.closing.is_set(): done.set(); return
            dialog = tk.Toplevel(self.root); dialog.title(title); dialog.geometry("680x500"); dialog.transient(self.root)
            ttk.Label(dialog, text="Review the exact change. Distances are metres. Save remains your choice.", wraplength=640).pack(padx=12, pady=12)
            body = tk.Text(dialog, wrap="word", font=("Consolas", 10)); body.pack(fill="both", expand=True, padx=12)
            body.insert("1.0", text); body.configure(state="disabled")
            def finish(yes=False): answer["yes"] = yes and not answer["expired"]; done.set(); dialog.destroy()
            row = ttk.Frame(dialog); row.pack(fill="x", padx=12, pady=12)
            ttk.Button(row, text="Cancel", command=finish).pack(side="right")
            ttk.Button(row, text="Apply one undoable batch", command=lambda: finish(True)).pack(side="right", padx=8)
            dialog.protocol("WM_DELETE_WINDOW", finish)
            dialog.grab_set()
            def watch():
                if done.is_set(): return
                if answer["expired"] or self.closing.is_set(): finish(False)
                else: dialog.after(100, watch)
            watch()
        self.post(show)
        deadline = time.monotonic() + 180
        while not done.wait(0.1):
            if self.closing.is_set() or time.monotonic() > deadline or (self.busy and self.agent and self.agent.cancel.is_set()):
                answer["expired"] = True
                return False
        return answer["yes"]

    def reset(self):
        if self.available() and self.agent:
            self.agent.reset(); self.append("\nNew conversation. Model changes are unchanged.\n", "system")

    def attach(self):
        paths = filedialog.askopenfilenames(parent=self.root, filetypes=[("Images and PDF", "*.png *.jpg *.jpeg *.webp *.pdf")])
        try:
            for name in paths:
                if len(self.attachments) >= 4: raise ValueError("Attach up to 4 files per message.")
                path = Path(name)
                if path.stat().st_size > 8*1024*1024: raise ValueError("Each attachment must be at most 8 MB.")
                mime = mimetypes.guess_type(name)[0]
                if mime not in ("image/png", "image/jpeg", "image/webp", "application/pdf"): raise ValueError("Unsupported attachment.")
                source = {"type": "base64", "media_type": mime, "data": base64.b64encode(path.read_bytes()).decode()}
                self.attachments.append({"type": "document" if mime == "application/pdf" else "image", "source": source})
            self.attached.set(f"{len(self.attachments)} attachment(s)")
        except Exception as exc: messagebox.showerror("Attachment", str(exc), parent=self.root)

    def apply_mcp(self):
        if self.server: self.server.stop(); self.server = None
        if self.cfg.mcp and self.backend:
            try: self.server = mcp.Server(self.backend, self.cfg, self.confirm)
            except OSError as exc: self.fail("MCP could not start (port occupied?): " + str(exc))

    def show_mcp(self):
        if not self.available(): return
        dialog = tk.Toplevel(self.root); dialog.title("ArchiGAD MCP connection"); dialog.geometry("740x250")
        text = self.server.command() if self.server else "Enable Local MCP server in Settings after connecting to Archicad."
        ttk.Label(dialog, text="Runs on loopback while ArchiGAD is open. Uses the same approval and busy gate as chat.", wraplength=700).pack(padx=12, pady=12)
        field = tk.Text(dialog, height=5, wrap="word"); field.pack(fill="both", expand=True, padx=12); field.insert("1.0", text); field.configure(state="disabled")
        def copy(): self.root.clipboard_clear(); self.root.clipboard_append(text)
        ttk.Button(dialog, text="Copy connection command", command=copy).pack(pady=12)

    def show_memory(self):
        if not self.available(): return
        dialog = tk.Toplevel(self.root); dialog.title("ArchiGAD memory"); dialog.geometry("660x480")
        stores = [memory.Memory.load_user()]
        if self.backend: stores.append(memory.Memory.load_board(self.backend.ref))
        body = tk.Text(dialog, wrap="word"); body.pack(fill="both", expand=True, padx=10, pady=10)
        for store in stores: body.insert("end", store.scope.upper() + "\n" + store.to_display() + "\n\n")
        body.configure(state="disabled")
        ttk.Label(dialog, text="Ask ArchiGAD to remember a preference or forget a note by its ID.").pack(pady=8)

    def settings(self):
        if not self.available(): return
        held = self.backend.gate if self.backend else None
        if held and not held.acquire(False): return
        cfg = self.cfg
        dialog = tk.Toplevel(self.root); dialog.title("ArchiGAD Settings"); dialog.geometry("670x750"); dialog.transient(self.root); dialog.grab_set()
        def finish():
            if held: held.release()
            dialog.destroy()
        dialog.protocol("WM_DELETE_WINDOW", finish)
        panel = ttk.Frame(dialog, padding=15); panel.pack(fill="both", expand=True)
        fields = {}
        entries = [("provider", "Provider (anthropic / openai)", cfg.provider), ("model", "Anthropic model", cfg.anthropic_model),
                   ("openaiModel", "OpenAI-compatible model", cfg.openai_model), ("openaiBaseUrl", "OpenAI-compatible API base URL", cfg.openai_base_url),
                   ("key", "New API key for selected provider (blank keeps existing)", ""), ("workspaceId", "Anthropic workspace ID (optional)", cfg.workspace_id or ""),
                   ("effort", "Effort (low / medium / high / xhigh / max)", cfg.effort), ("maxTokens", "Max output tokens", str(cfg.max_tokens)),
                   ("contextBudget", "Conversation restart budget (tokens)", str((config._read_json() or {}).get("contextBudget", 100000))),
                   ("mcpPort", "Local MCP port", str(cfg.mcp_port))]
        for row, (key, label, value) in enumerate(entries):
            ttk.Label(panel, text=label).grid(row=row*2, column=0, columnspan=2, sticky="w")
            field = ttk.Entry(panel, show="*" if key == "key" else ""); field.insert(0, value); field.grid(row=row*2+1, column=0, columnspan=2, sticky="ew", pady=(2, 5)); fields[key] = field
        panel.columnconfigure(0, weight=1)
        approve = tk.BooleanVar(value=cfg.auto_approve); enabled = tk.BooleanVar(value=cfg.mcp)
        ttk.Checkbutton(panel, text="Auto-approve model edits", variable=approve).grid(row=20, column=0, sticky="w", pady=5)
        ttk.Checkbutton(panel, text="Local MCP server", variable=enabled).grid(row=20, column=1, sticky="w")
        telemetry = tk.BooleanVar(value=cfg.telemetry)
        ttk.Checkbutton(panel, text="Collect anonymous usage data", variable=telemetry).grid(row=21, column=0, columnspan=2, sticky="w")
        imported = {}
        def import_settings():
            picker = filedialog.askopenfilename(parent=dialog, title="Choose another GAD config.json", initialdir=config._appdata(), filetypes=[("GAD settings", "config.json")])
            if not picker: return
            try:
                data = json.loads(Path(picker).read_text(encoding="utf-8-sig"))
                for key, field in fields.items():
                    if key != "key" and key in data and key not in ("mcpPort",): field.delete(0, "end"); field.insert(0, str(data[key]))
                for key in ("apiKeyEnc", "openaiApiKeyEnc", "openaiPrices"):
                    if data.get(key): imported[key] = data[key]
                messagebox.showinfo("Import ready", "Provider/model settings and encrypted keys will be copied when you click Save.", parent=dialog)
            except Exception as exc: messagebox.showerror("Import", str(exc), parent=dialog)
        def verify(values, testing=False):
            provider = values["provider"]
            if provider not in ("anthropic", "openai"):
                raise ValueError("Select anthropic or openai.")
            compatible = provider == "openai"
            model = values["openaiModel" if compatible else "model"]
            root = config.normalize_base_url(values["openaiBaseUrl"])
            if compatible:
                problem = client.provider_checks.endpoint_problem(root)
                if problem: raise ValueError(problem)
            encrypted = imported.get("openaiApiKeyEnc" if compatible else "apiKeyEnc")
            key = values["key"] or (config._decrypt(encrypted)[0] if encrypted else cfg.key_for(provider)[0])
            if not key:
                if testing: raise ValueError("Enter the provider key first.")
                return True  # A local MCP session needs no provider.
            changed = compatible and root != cfg.openai_base_url
            if not testing and not (changed or values["key"] or encrypted or model != cfg.model or
                                    provider != cfg.provider or values["workspaceId"] != (cfg.workspace_id or "")):
                return True
            if (changed or encrypted) and not values["key"] and not messagebox.askyesno(
                    "Provider check", "Use the stored key with " + (root if compatible else "Anthropic") + "?",
                    parent=dialog, default="no"):
                return False
            ok, msg = client.verify_api_key(key, provider, root, model=model, workspace_id=values["workspaceId"])
            if testing:
                (messagebox.showinfo if ok else messagebox.showwarning)("Model check", msg, parent=dialog)
                return ok
            return ok or messagebox.askyesno("Model check", msg + "\n\nSave unverified settings?",
                                               parent=dialog, default="no")

        def test():
            try: verify({key: field.get().strip() for key, field in fields.items()}, True)
            except ValueError as exc: messagebox.showwarning("Model check", str(exc), parent=dialog)

        def save():
            try:
                values = {key: field.get().strip() for key, field in fields.items()}
                if values["provider"] not in ("anthropic", "openai"): raise ValueError("Provider must be anthropic or openai.")
                if values["effort"] not in config.EFFORTS: raise ValueError("Choose a supported effort level.")
                if not 1024 <= int(values["mcpPort"]) <= 65535: raise ValueError("MCP port must be 1024..65535.")
                if not 256 <= int(values["maxTokens"]) <= 200000: raise ValueError("Max output tokens must be 256..200000.")
                if not 8000 <= int(values["contextBudget"]) <= 2000000: raise ValueError("Context budget must be 8000..2000000.")
                from urllib.parse import urlparse
                url = urlparse(values["openaiBaseUrl"])
                if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password: raise ValueError("Enter an HTTP(S) API base URL without credentials in the URL.")
                if not verify(values): return
                data = config._read_json() or config._template(); data.update(imported)
                data.update({k: v for k, v in values.items() if k != "key"})
                for key in ("mcpPort", "maxTokens", "contextBudget"): data[key] = int(data[key])
                data.update(autoApprove=approve.get(), mcp=enabled.get(), telemetry=telemetry.get())
                config._write(data)
                if values["key"]: config.save_api_key(values["key"], values["provider"], keep_provider=True)
                self.cfg = config.Config.load()
                if self.backend: self.agent = Agent(self.cfg, self.backend)
                self.apply_mcp(); finish()
                self.status.set("Settings saved. A new conversation will use the selected provider.")
            except Exception as exc: messagebox.showerror("Settings", redact(exc, cfg), parent=dialog)
        ttk.Button(panel, text="Import existing GAD settings…", command=import_settings).grid(row=22, column=0, sticky="w", pady=10)
        buttons = ttk.Frame(panel)
        buttons.grid(row=22, column=1, sticky="e", pady=10)
        ttk.Button(buttons, text="Test", command=test).pack(side="left", padx=4)
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=save).pack(side="left")

    def close(self):
        if self.busy or (self.backend and self.backend.gate.locked()):
            self.stop(); self.status.set("Wait for the active operation to finish, then close ArchiGAD."); return
        if self.backend and not self.backend.gate.acquire(False): return
        self.closing.set()
        if self.server: self.server.stop()
        self.root.destroy()


def main(port=None):
    root = tk.Tk()
    Window(root, port=port)
    root.mainloop()
