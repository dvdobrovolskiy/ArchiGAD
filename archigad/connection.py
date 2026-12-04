# SPDX-License-Identifier: AGPL-3.0-or-later
"""Archicad's official JSON transport. A connection never silently changes ports."""
import concurrent.futures
import hashlib
import http.client
import json
import threading
import uuid


class HostError(RuntimeError):
    pass


class NativeRejected(HostError):
    """The bridge explicitly returned a rejected operation, not a lost/invalid reply."""


class Connection:
    def __init__(self, port, timeout=15):
        self.port = int(port)
        if not 19723 <= self.port <= 19743:
            raise ValueError("Choose an Archicad port from 19723 to 19743.")
        self.timeout = timeout
        self.lock = threading.RLock()

    def call(self, command, parameters=None):
        data = {"command": command}
        if parameters is not None:
            data["parameters"] = parameters
        with self.lock:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
            try:
                conn.request("POST", "/", json.dumps(data, allow_nan=False).encode("utf-8"), {"Content-Type": "application/json"})
                response = conn.getresponse()
                raw = response.read(16 * 1024 * 1024 + 1)
                if response.status != 200 or len(raw) > 16 * 1024 * 1024:
                    raise HostError("Archicad returned an invalid/oversized response.")
                result = json.loads(raw)
                if not result.get("succeeded"):
                    raise HostError(str(result.get("error", result)))
                return result.get("result", {})
            finally:
                conn.close()

    def native(self, operation, **kwargs):
        response = self.call("API.ExecuteAddOnCommand", {"addOnCommandId": {"commandNamespace": "ArchiGAD", "commandName": "Execute"},
                                                        "addOnCommandParameters": dict(kwargs, operation=operation)})
        result = response.get("addOnCommandResponse", {})
        if not isinstance(result, dict) or not result:
            raise HostError("Invalid native bridge response.")
        if "error" in result:
            raise NativeRejected(str(result["error"]))
        return result

    def navigator(self):
        return self.call("API.GetNavigatorItemTree", {"navigatorTreeId": {"type": "ProjectMap"}})

    def identity(self):
        # Project Map root UUID survives normal editing. Never hash all tree items: they change.
        tree = self.navigator().get("navigatorTree", {})
        root = tree.get("rootItem", {})
        children = [item.get("navigatorItem", {}) for item in root.get("children", [])]
        project = next((item for item in children if item.get("type") == "ProjectMapRootItem"), root)
        guid = project.get("navigatorItemId", {}).get("guid")
        if not guid:
            raise HostError("Archicad did not return a project identity; cannot bind this connection safely.")
        return str(uuid.UUID(guid)), project.get("name") or "Archicad project"


def discover():
    def probe(port):
        try:
            info = Connection(port, timeout=0.6).call("API.GetProductInfo")
            if "version" in info:
                return dict(info, port=port)
        except (OSError, ValueError, http.client.HTTPException, HostError):
            pass
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        return [r for r in pool.map(probe, range(19723, 19744)) if r]


class ProjectRef:
    def __init__(self, identity, title):
        self.key = hashlib.sha256(identity.encode()).hexdigest()[:32]
        self.title = title
