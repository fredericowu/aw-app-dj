"""DJ service: /healthz at once, engine report on one guarded path.

First boot renders the seed songs in a background thread into the data volume
(/data = $AW_APP_DATA). The service never waits for it.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dj import firstboot

DATA = firstboot.DEFAULTS["data"]
# Skeleton paths are kept exactly as they were; nothing public is added or changed here.
OK_PATHS = {"/healthz", "/", "/public/ping", "/api/apps/dj/public/ping"}
# Guarded: under /api/apps/dj and NOT in public_paths, so the edge requires a session.
ENGINE_CHECK = {"/engines/check", "/api/apps/dj/engines/check"}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ENGINE_CHECK:
            code, body = 200, firstboot.check(DATA)
        elif path in OK_PATHS:
            code, body = 200, {"ok": True, "app": "dj"}
        else:
            code, body = 404, {"error": "not found"}
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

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
    threading.Thread(target=_first_boot, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
