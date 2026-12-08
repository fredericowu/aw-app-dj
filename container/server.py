"""Stub service for the DJ skeleton release: health and ping only."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OK_PATHS = {"/healthz", "/", "/public/ping", "/api/apps/dj/public/ping"}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        code, body = (200, {"ok": True, "app": "dj"}) if self.path.split("?")[0] in OK_PATHS else (404, {"error": "not found"})
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
