"""Own-widget smoke checks; does not automate Archicad or replace visual QA."""
import os
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from archigad.ui import Window
from archigad.agent import Agent
from archigad.backend import Backend
from test_core import FakeHost

with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"ARCHIGAD_HOME": temp}), patch.object(Window, "find"):
    root = tk.Tk()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args)
    with patch("archigad.ui.family_telemetry.session"):
        window = Window(root)
    window.backend = Backend(19723, FakeHost())
    window.agent = Agent(window.cfg, window.backend)
    window.show_memory()
    window.show_mcp()
    window.settings()
    dialogs = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
    settings = next(w for w in dialogs if w.title() == "ArchiGAD Settings")
    assert window.backend.gate.locked()
    def descend(widget):
        for child in widget.winfo_children():
            yield child
            yield from descend(child)
    save = next(w for w in descend(settings) if w.winfo_class() == "TButton" and w.cget("text") == "Save")
    save.invoke()
    root.update()
    assert not window.backend.gate.locked()
    assert not errors, errors
    window.close()
print("PASS: main window, memory, MCP information, settings save and gate release.")
