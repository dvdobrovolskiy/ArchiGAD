# Validation — 2026-11-14

Environment: Windows, Python 3.12.10, Archicad 30 build 3001 INT, official DevKit 30.3000,
portable Microsoft MSVC 19.44.35228 and Windows SDK 10.0.26100.0.

| Check | Observed outcome |
|---|---|
| `python tests/test_core.py` | PASS, 20 tests. Mock host/provider, temporary settings and local HTTP servers only |
| `python tests/test_ui.py` | PASS: main Tk widgets, memory/MCP dialogs, Settings Save and lock release. Hidden own-app widget test, not visual QA |
| `python -m compileall -q archigad` | PASS |
| `./build-native.ps1` | PASS, x64 `dist/ArchiGAD.apx`, SDK demo MDID; resources compiled and native library linked |
| `python -m archigad --probe` | Two live instances at 19727/19728, both Archicad 30 build 3001 INT |
| `python -m archigad --inspect --port 19727` and `--port 19728` | Live context successful; both empty projects, native bridge unavailable |
| Backend list_elements/get_selection/list_properties | Live reads successful, General_ElementID property found; no mutations |
| Temporary install/uninstall | PASS, existing config sentinel preserved; no shortcuts created in test |
| `./install.ps1 -Launch -Port 19727` | Installed companion and native build under APPDATA/ArchiGAD; Desktop/Start menu shortcuts; launched Pythonw; process window title confirmed as ArchiGAD |

Important findings: two blank projects returned the same ProjectMapRootItem GUID. Storage
now isolates read-only/unsaved sessions; native project sessions are required for reliable
mutation identity. The VS 2026 v145 compiler was incompatible with this SDK; official v143
packages extracted locally resolved it. CRT Store import libraries and compiler language
resources are required alongside Desktop libraries. No system compiler replacement was made.

Not verified: native add-on loading in licensed Archicad (needs registered DeveloperId/LocalId),
live geometry, rollback/Undo, native project-switch/queued-expiry behavior, visual layout,
paid AI providers, model signatures/cache hits, attachments against a live provider, saved
project identity across Save As/teamwork. The desktop-control native pipe was unavailable.
No drawings were changed or saved, and no paid AI calls were made.
