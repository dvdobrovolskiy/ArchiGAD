# SPDX-License-Identifier: AGPL-3.0-or-later
"""One executor shared by chat and MCP; no arbitrary native command or Python escape hatch."""
import json
import math
from pathlib import Path
import secrets
import threading
import time
import uuid

from . import config, memory
from .connection import Connection, ProjectRef, HostError, NativeRejected


def schema(name, description, properties=None, required=()):
    return {"name": name, "description": description,
            "input_schema": {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": False}}


def guids(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 100:
        raise ValueError("Supply 1..100 element GUIDs.")
    return [{"elementId": {"guid": str(uuid.UUID(str(value)))}} for value in values]


def validate_operations(operations):
    if not isinstance(operations, list) or not 1 <= len(operations) <= 100:
        raise ValueError("Supply 1..100 edit operations.")
    allowed = {"create": {"action", "type", "start", "end", "height", "thickness", "elevation", "origin", "width", "depth", "story"},
               "move": {"action", "guids", "dx", "dy", "dz"}, "delete": {"action", "guids"}}
    for op in operations:
        if not isinstance(op, dict) or op.get("action") not in allowed:
            raise ValueError("Supported actions: create, move, delete.")
        if set(op) - allowed[op["action"]]:
            raise ValueError("Unsupported edit fields: " + ", ".join(sorted(set(op) - allowed[op["action"]])))
        for key in ("height", "thickness", "elevation", "width", "depth", "dx", "dy", "dz"):
            if key in op and (isinstance(op[key], bool) or not isinstance(op[key], (float, int)) or not math.isfinite(op[key]) or abs(op[key]) > 1e6):
                raise ValueError("Invalid dimension: " + key)
        if "story" in op and (type(op["story"]) is not int or not -1000 <= op["story"] <= 1000):
            raise ValueError("Story must be an integer index.")
        if op["action"] == "create":
            kind = op.get("type")
            if kind not in ("wall", "line", "slab"):
                raise ValueError("Create supports walls, lines and rectangular slabs.")
            for key in (("origin",) if kind == "slab" else ("start", "end")):
                point = op.get(key)
                if not isinstance(point, list) or len(point) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e6 for v in point):
                    raise ValueError(key + " must be [x,y] in metres.")
            if kind != "slab" and math.dist(op["start"], op["end"]) < 0.0001:
                raise ValueError("Zero-length element.")
            for key in (("width", "depth", "thickness") if kind == "slab" else (("height", "thickness") if kind == "wall" else ())):
                if op.get(key, 0 if key in ("width", "depth") else 1) <= 0:
                    raise ValueError(key + " must be positive.")
        else:
            guids(op.get("guids"))
    # Snapshot the reviewed input so it cannot be modified during an approval dialog.
    return json.loads(json.dumps(operations, allow_nan=False))


class Backend:
    def __init__(self, port, connection=None):
        self.connection = connection or Connection(port)
        self.gate = threading.Lock()
        self.uncertain = False
        self.reconnect()

    def reconnect(self):
        product = self.connection.call("API.GetProductInfo")
        self.identity, title = self.connection.identity()
        self.product = product
        self.native_info = None
        try:
            self.native_info = self.connection.native("context")
        except HostError:
            pass  # The companion is useful for reading even before the native add-on is loaded.
        if self.native_info:
            title = self.native_info.get("title", title)
        # Template navigator IDs are reused across projects. Never use them as storage keys.
        native_path = (self.native_info or {}).get("path")
        scope = ("path:" + str(Path(native_path).resolve()).casefold()) if native_path else "session:" + str(uuid.uuid4())
        self.ref = ProjectRef(scope, title)
        self.uncertain = False

    def assert_project(self):
        identity, _ = self.connection.identity()
        if identity != self.identity:
            raise HostError("The open project changed. Use Reconnect to start a new conversation.")
        if self.native_info:
            current = self.connection.native("context")
            if current.get("session") != self.native_info.get("session"):
                raise HostError("The Archicad project session changed. Reconnect before continuing.")
            return current
        return None

    def schemas(self):
        ids = {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 100}
        paged = {"offset": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 200}}
        result = [schema("get_context", "Read the connected project, units and available capabilities."),
                  schema("list_elements", "Page through live elements and their types. Use GUIDs in detail tools.", paged),
                  schema("get_selection", "Read the elements selected in Archicad."),
                  schema("get_bounding_boxes", "Read 3D bounding boxes in metres.", {"guids": ids}, ["guids"]),
                  schema("list_properties", "Find available property names; filter by a substring.", dict(paged, query={"type": "string"})),
                  schema("get_properties", "Read values. Built-in name: General_ElementID. User property: [group,name].",
                         {"guids": ids, "properties": {"type": "array", "minItems": 1, "maxItems": 20, "items": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 2}]}}}, ["guids", "properties"]),
                  schema("get_navigator", "Read the Project Map (stories, sections, views)."),
                  schema("remember", "Save a user preference or project note outside the model.", {"text": {"type": "string"}, "scope": {"type": "string", "enum": ["user", "project"]}}, ["text"]),
                  schema("forget", "Remove a remembered note by ID.", {"id": {"type": "string"}, "scope": {"type": "string", "enum": ["user", "project"]}}, ["id"])]
        if self.native_info:
            result.append(schema("edit_model", "Apply 1..100 approved operations as ONE native undo step. All distances METRES. "
                "create wall/line: {action:'create',type:'wall'|'line',start:[x,y],end:[x,y],height:3,thickness:0.2,elevation:0,story:0}. "
                "create slab: {action:'create',type:'slab',origin:[x,y],width:6,depth:4,thickness:0.2,elevation:0,story:0}. "
                "move: {action:'move',guids:[...],dx:1,dy:0,dz:0}. delete: {action:'delete',guids:[...]}. "
                "Omit story to use host defaults. Native defaults supply materials/layers. Never saves the project. Verify afterward.",
                {"operations": {"type": "array", "items": {"type": "object"}, "minItems": 1, "maxItems": 100}}, ["operations"]))
        return result

    def context(self):
        native = self.assert_project()
        count = len(self.connection.call("API.GetAllElements").get("elements", []))
        return {"title": self.ref.title, "port": self.connection.port, "archicad": self.product, "elements": count,
                "units": "metres, square metres, cubic metres and radians", "native_bridge": bool(native),
                "edits": "walls, rectangular slabs, lines, move/delete; one undo step" if native else "Unavailable until ArchiGAD.apx loads",
                "save_policy": "Never auto-save. Save and undo in Archicad.", "mutation_outcome_uncertain": self.uncertain,
                "identity_limit": "Without the native bridge, reconnect after switching projects; project notes/history are connection-session scoped.",
                "native": native}

    def context_text(self):
        return json.dumps(self.context(), ensure_ascii=False)

    def execute(self, name, inp, env):
        if name not in {tool["name"] for tool in self.schemas()}:
            raise ValueError("Tool is unavailable: " + str(name))
        self.assert_project()
        if name == "get_context": result = self.context()
        elif name == "get_selection": result = self.connection.call("API.GetSelectedElements")
        elif name == "get_navigator": result = self.connection.navigator()
        elif name == "get_bounding_boxes": result = self.connection.call("API.Get3DBoundingBoxes", {"elements": guids(inp.get("guids"))})
        elif name == "list_elements":
            offset, limit = self.page(inp)
            if self.native_info:
                result = self.connection.native("elements", offset=offset, limit=limit)
            else:
                all_ids = self.connection.call("API.GetAllElements").get("elements", [])
                selected = all_ids[offset:offset+limit]
                types = self.connection.call("API.GetTypesOfElements", {"elements": selected}) if selected else {}
                result = {"total": len(all_ids), "offset": offset, "elements": selected, "types": types}
        elif name == "list_properties":
            offset, limit = self.page(inp)
            properties = self.connection.call("API.GetAllPropertyNames").get("properties", [])
            query = str(inp.get("query", "")).casefold()
            matches = [p for p in properties if query in json.dumps(p, ensure_ascii=False).casefold()]
            result = {"total": len(matches), "offset": offset, "properties": matches[offset:offset+limit]}
        elif name == "get_properties":
            props = inp.get("properties")
            if not isinstance(props, list) or not 1 <= len(props) <= 20: raise ValueError("Supply 1..20 property names.")
            names = []
            for prop in props:
                if isinstance(prop, str): names.append({"type": "BuiltIn", "nonLocalizedName": prop})
                elif isinstance(prop, list) and len(prop) == 2 and all(isinstance(s, str) for s in prop): names.append({"type": "UserDefined", "localizedName": prop})
                else: raise ValueError("Expected a built-in property name or [group,name].")
            found = self.connection.call("API.GetPropertyIds", {"properties": names}).get("properties", [])
            if any("error" in row or "propertyId" not in row for row in found) or len(found) != len(props):
                raise ValueError("Some property names were not found: " + json.dumps(found))
            result = self.connection.call("API.GetPropertyValuesOfElements", {"elements": guids(inp.get("guids")), "properties": found})
            result["property_names"] = props
        elif name in ("remember", "forget"):
            scope = inp.get("scope", "project")
            if scope not in ("user", "project"): raise ValueError("Scope must be user or project.")
            store = memory.Memory.load_user() if scope == "user" else memory.Memory.load_board(self.ref)
            if name == "remember":
                entry = store.add(str(inp.get("text", "")))
                result = "Saved note " + entry.id
            else:
                result = str(store.remove(str(inp.get("id", ""))))
        elif name == "edit_model":
            if self.uncertain:
                raise HostError("A previous edit timed out. Inspect the model and explicitly Reconnect before another write.")
            operations = validate_operations(inp.get("operations"))
            before = self.assert_project()
            cancel = env.get("cancel")
            if cancel and cancel.is_set(): raise RuntimeError("Stopped before editing; no changes made.")
            if not env["config"].auto_approve:
                confirm = env.get("confirm")
                if confirm is None or not confirm("Edit Archicad model (metres)", json.dumps(operations, ensure_ascii=False, indent=2)):
                    raise RuntimeError("User declined; no changes made.")
            if cancel and cancel.is_set(): raise RuntimeError("Stopped before editing; no changes made.")
            after = self.assert_project()
            if before["revision"] != after["revision"]: raise HostError("Project changed while awaiting approval; inspect and re-plan.")
            token_file = Path(config.app_dir()) / "bridge-token.txt"
            if not token_file.exists():
                token_file.parent.mkdir(parents=True, exist_ok=True)
                with token_file.open("x", encoding="ascii") as f: f.write(secrets.token_hex(32))
            try:
                result = self.connection.native("apply", token=token_file.read_text(encoding="ascii").strip(),
                    session=before["session"], revision=before["revision"], expires_unix=time.time()+10, operations=operations)
            except NativeRejected:
                raise
            except Exception:
                self.uncertain = True
                raise HostError("Connection failed during an edit; outcome is UNKNOWN. Inspect Archicad, then Reconnect. Do not repeat blindly.") from None
        else: raise ValueError("Unknown tool.")
        # A read that straddles a project change must not be handed to the agent as valid data.
        self.assert_project()
        return json.dumps(result, ensure_ascii=False) if not isinstance(result, str) else result

    @staticmethod
    def page(inp):
        offset, limit = inp.get("offset", 0), inp.get("limit", 100)
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 200:
            raise ValueError("Use offset >= 0 and limit 1..200.")
        return offset, limit
