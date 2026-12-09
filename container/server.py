"""DJ service: /healthz at once, engine report and library/mirror status on guarded paths.

First boot imports the seed songs and renders them in a background thread into the data volume
(/data = $AW_APP_DATA). The service never waits for it. A mirror thread commits the library and
pushes it every 30 s when a token has been armed through POST /mirror/credential (held in memory
only: never echoed, never stored, no GET counterpart).
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dj import firstboot, library, mirror, stationdb

DATA = firstboot.DEFAULTS["data"]
# Skeleton paths are kept exactly as they were; nothing public is added or changed here.
OK_PATHS = {"/healthz", "/", "/public/ping", "/api/apps/dj/public/ping"}
PREFIX = "/api/apps/dj"
# Guarded: under /api/apps/dj and NOT in public_paths, so the edge requires a session.
ENGINE_CHECK = {"/engines/check", PREFIX + "/engines/check"}
GET_ROUTES = {"/library/status", "/mirror/status"}
POST_ROUTES = {"/mirror/credential", "/mirror/sync"}
CREDENTIAL_LIMIT = 4096

STATE = {"lib": None, "mirror": None, "conn": None}


def init_state(data: Path, remote: str = "", branch: str = "main") -> dict:
    lib = library.Library(data)
    lib.init()
    conn = stationdb.open_db(data / "station.db")
    STATE.update(lib=lib, conn=conn, mirror=mirror.Mirror(lib, conn, remote, branch))
    return STATE


def _norm(path: str) -> str:
    return path[len(PREFIX):] if path.startswith(PREFIX + "/") else path


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body=None):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(code)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ENGINE_CHECK:
            return self._send(200, firstboot.check(DATA))
        if path in OK_PATHS:
            return self._send(200, {"ok": True, "app": "dj"})
        n = _norm(path)
        if n == "/library/status" and STATE["lib"]:
            return self._send(200, STATE["lib"].status())
        if n == "/mirror/status" and STATE["mirror"]:
            return self._send(200, STATE["mirror"].status())
        self._send(404, {"error": "not found"})

    def do_POST(self):
        n = _norm(self.path.split("?")[0])
        if n not in POST_ROUTES or not STATE["mirror"]:
            return self._send(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length") or 0)
        if n == "/mirror/credential":
            if length > CREDENTIAL_LIMIT:
                return self._send(413, {"error": "body too large"})
            STATE["mirror"].arm(self.rfile.read(length).decode("utf-8", "ignore"))
            threading.Thread(target=STATE["mirror"].tick, kwargs={"force": True}, daemon=True).start()
            return self._send(204)
        if length:
            self.rfile.read(min(length, CREDENTIAL_LIMIT))
        self._send(200, STATE["mirror"].tick(force=True))

    def log_message(self, *a):
        pass


def _first_boot():
    try:
        firstboot.run(**{k: v for k, v in firstboot.DEFAULTS.items()})
    except Exception as e:  # the service stays up; the doctor check reports the failure
        try:
            firstboot._write(DATA / "engine-report.json", {"state": "complete", "started_at": 0, "finished_at": 0,
                                                           "engines": [], "error": str(e)})
        except OSError:
            pass


if __name__ == "__main__":
    init_state(DATA, os.environ.get("DJ_MIRROR_REMOTE", ""), os.environ.get("DJ_MIRROR_BRANCH", "main") or "main")
    threading.Thread(target=_first_boot, daemon=True).start()
    threading.Thread(target=mirror.loop, args=(STATE["mirror"], 30.0), daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
