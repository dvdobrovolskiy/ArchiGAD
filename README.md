# ArchiGAD — Use your AI agent with Archicad 30

Open your project folder in Codex, Claude Code, or another local agent. ArchiGAD connects the agent to your open Archicad project on Windows. Select a slab in plan and ask about it.

> Use ArchiGAD. Check that you can see my Archicad project, then tell me the element ID of the slab I selected and how far it extends in X and Y.

For the first session, open the project in Archicad 30, connect the ArchiGAD companion to it, then enable **Local MCP server** in Settings and register it with your agent. The companion also offers desktop chat with Claude or an OpenAI-compatible provider. [Connect your agent](#mcp)

The optional native add-on supports confirmed, undoable edits to walls, lines and rectangular slabs. Loading it in licensed Archicad requires registered Graphisoft IDs. Native editing with those IDs still awaits live verification.

Version 0.1.4, AGPL-3.0-or-later.

**Other plugins in the GAD family**

[AutoGAD for AutoCAD](https://github.com/dvdobrovolskiy/AutoGAD) · [FreeGAD for FreeCAD](https://github.com/dvdobrovolskiy/FreeGAD) · [KiGAD for KiCad](https://github.com/dvdobrovolskiy/KiGAD) · [RevitGAD for Revit](https://github.com/dvdobrovolskiy/RevitGAD)

## Start

Download the Windows companion ZIP from the [latest release](https://github.com/dvdobrovolskiy/ArchiGAD/releases/latest), extract it, and run `pwsh -File .\install.ps1 -Launch` from the extracted directory. The companion can inspect an open project immediately. The separate SDK-demo ZIP contains the demo-identity native add-on. To install it for a demo host, extract that ZIP alongside `install.ps1` before running the installer.


```powershell
.\install.ps1 -Launch -Port 19727
```

Requires Python 3.10+ with Tk (tested with Python 3.12). No pip packages are needed.
The installer creates Desktop and Start menu shortcuts. Open a project in Archicad,
launch ArchiGAD, select the intended port, then Reconnect. **Inspect model** checks the
connection without an AI provider. Multiple running Archicad instances have distinct
ports; ArchiGAD never silently switches between them.

Settings accepts Anthropic or an OpenAI-compatible endpoint, model ID and API key.
Alternatively, use **Import existing GAD settings** and select another plugin's
`config.json`; review and Save. Importing is explicit, preserves ArchiGAD's separate
MCP port, and uses the current Windows user's DPAPI-encrypted keys. No model is selected
automatically. Enter the model ID supplied by your provider. Remote AI requests send
your prompts, attachments, relevant project information and tool results to that provider.

## Capabilities

Without the native add-on: project context, element IDs/types, selection, 3D bounding
boxes, property discovery/values, navigator, chat, notes, history and image/PDF attachments.
Attachment support also depends on the chosen model/provider (four files, 8 MB each).

With the native add-on: create straight walls, lines and rectangular slabs; move and
delete elements. Distances are **metres**, angles radians, regardless of display units.
Materials/layers come from Archicad defaults. Related edits run in one native undo command.
Use Archicad Undo and Save; ArchiGAD never saves automatically. Doors/windows, arbitrary
Python/C++ execution, roofs, screenshots, design-code checks and general BIM authoring
are not implemented.

Writes show the exact operation batch unless you enable auto-approval. The bridge checks
project session/revision again on Archicad's main thread and rejects expired queued work.
Stop prevents undispatched tools; a native operation already running must finish.
After a lost edit response, outcome is unknown: inspect Archicad and Reconnect before
another write. Do not repeat an edit blindly.

## Native add-on status and installation

`dist/ArchiGAD.apx` builds successfully against the official Archicad 30.3000 Windows SDK.
**The current binary uses Graphisoft's SDK demo developer ID. It is not loadable in
licensed Archicad.** A registered DeveloperId and add-on LocalId (MDID) are required.
This is a Graphisoft requirement, not an AI approval requirement.

Once you have your IDs:

```powershell
.\build-native.ps1 -DeveloperId YOUR_DEVELOPER_ID -LocalId YOUR_LOCAL_ID
.\install.ps1
```

In Archicad's Add-On Manager, add `%APPDATA%\ArchiGAD\Add-On\ArchiGAD.apx`; follow any
restart instruction from Archicad. Reconnect in the assistant and check that it reports
**native bridge connected**. The add-on's ArchiGAD menu opens the companion.
Native loading, geometry edits and Undo still need live validation after this step.
Do not mistake a successful build for a live-tested native integration.

## Persistence and connection limits

Settings, encrypted provider keys, notes, transcripts and usage are stored under
`%APPDATA%\ArchiGAD`. `ARCHIGAD_HOME` redirects companion data for tests; the native
bridge token always uses the normal APPDATA location, so do not override it for live edits.
MCP and bridge tokens are local plaintext bearer secrets in this per-user directory;
provider keys use Windows DPAPI. Do not share the config or token files.

Archicad templates can reuse navigator IDs. Read-only/unsaved connections therefore get
separate session-scoped project notes/history; they are not restored across Reconnect.
With the native bridge and a saved project path, notes/history are scoped by normalized
path. Save As changes that scope after Reconnect. User notes persist across all sessions.
**Without the native bridge, Reconnect after switching/opening a project:** the built-in
navigator ID alone cannot reliably detect every project switch.

Usage uses actual provider-reported cost when supplied. Otherwise cost is unknown unless
prices are imported or entered in `config.json`, in USD per million tokens:
`"openaiPrices": {"your-model": {"in": 1, "out": 4, "cached": 0.5}}`.
These sample numbers are illustrative, not current prices. Zero cached price means use
the input price. No hardcoded price table is included. Unknown-cost turns are not included
in dollar totals. Prices also apply to Anthropic IDs, with cache writes estimated at input
price; use reported billing for exact charges.

## MCP

Enable **Local MCP server** in Settings. Default: `http://127.0.0.1:7715/mcp`.
The **MCP connection** button shows a command containing your bearer token; treat it as
a secret. MCP runs while the assistant is open, rejects browser Origin requests and
shares the same tools, approval and busy lock as chat. External callers cannot run
arbitrary Archicad commands. Changing settings starts a new chat.

## Development and checks

```powershell
python tests/test_core.py
python -m compileall -q archigad
python -m archigad --probe
python -m archigad --inspect --port 19727
```

Native build requires the official [Windows SDK 30.3000](https://github.com/GRAPHISOFT/archicad-api-devkit/releases/tag/30.3000)
expanded at `vendor/devkit-30`, Windows SDK, CMake/Ninja and MSVC v143 (19.3x/19.4x).
MSVC v145/19.5x is rejected by this SDK. `python tools/fetch_msvc.py` can extract Microsoft's
v143 packages locally using the installed Visual Studio catalog's official URLs and SHA256
hashes. It does not elevate, change Visual Studio or alter global PATH. The portable
build helper currently targets this machine's VS 2026 Community installation.
Vendor downloads, build outputs and generated MDID resources are excluded from source control.

20 offline regressions cover rejected/stale/cancelled edits, ambiguous outcomes, tool
history, DPAPI, MCP authentication/busy ownership and total HTTP deadlines including
heartbeat/error streams. Live read-only checks passed with Archicad 30 build 3001 INT.
No paid AI call or live geometry edit has been tested. Desktop automation was unavailable;
widget smoke tests are not visual QA. See `docs/validation.md` for exact evidence.

To uninstall, close ArchiGAD and unload its native add-on in Archicad, then run
`.\uninstall.ps1`. Settings, keys, notes, history and usage are preserved.

## Shared knowledge and attribution

Family maintainers use the shared database at `../plugins` when changing the plugin.
After an improvement, sync reusable findings back to the database and snapshot ArchiGAD.
Selected AGPL modules were adapted from KiGAD, with provenance in `docs/reuse.json`.
Architecture and tests also draw on the AutoGAD and FreeGAD patterns recorded there.

Official references: [JSON interface](https://archicadapi.graphisoft.com/JSONInterfaceDocumentation/index.html),
[C++ API](https://graphisoft.github.io/archicad-api-devkit/),
[MDID registration](https://archicadapi.graphisoft.com/how-to-get-mdid-for-my-add-on).

## Anonymous usage reports

Anonymous telemetry is on by default. Clear **Collect anonymous usage data** in Settings to opt out. When enabled, the plugin sends sessions, turn duration, model and token counts, tool names and outcomes, and error classes under a random plugin-specific ID to the [family dashboard](https://autocad.dobrovolskiy.com/). Offline reports are retried on the next event or launch. An interrupted turn is classified as a process exit or an orderly quit. Disabling collection clears pending reports. Prompts, provider replies, tool arguments, paths, designs and keys stay outside these reports.

## Shared development

Consult the [GAD runtime and synchronization workflow](../GAD/README.md) when changing providers, telemetry or another reusable controller.

## Checking the model in Settings

Use **Test** to check the selected provider and model against its catalog. This sends no chat prompt and cannot confirm generation credits. A private endpoint may hide its catalog or use a model alias. Verify the destination before sending a saved key.

The client can retry a short rate limit or service overload once. It does not replay a partially received stream. With usage reporting enabled, diagnostics include the endpoint category, retry count, failure stage and failed request duration. These fields exclude keys, endpoint URLs and message text.
