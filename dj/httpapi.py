"""A route table for the container server: (method, path) -> handler(req). Paths are matched after the
/api/apps/dj prefix is stripped; the query string is parsed. A route registered with prefix=True also
matches <path><rest> and gets req.rest."""
from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

PREFIX = "/api/apps/dj"


def norm(path: str) -> str:
    return path[len(PREFIX):] if path.startswith(PREFIX + "/") else path


class Req:
    def __init__(self, handler, method: str):
        self.h, self.method = handler, method
        u = urlsplit(handler.path)
        self.path = norm(u.path)
        self.raw_path = u.path
        self.query = {k: v[-1] for k, v in parse_qs(u.query).items()}
        self.rest = ""

    @property
    def identity(self) -> str:
        """Set by the edge proxy from the verified session; any client copy is stripped there."""
        return self.h.headers.get("x-aw-identity-sub") or "unknown"

    def length(self) -> int:
        try:
            return int(self.h.headers.get("Content-Length") or 0)
        except ValueError:
            return 0

    def body(self, limit: int) -> bytes:
        return self.h.rfile.read(min(self.length(), limit))

    def json(self, limit: int = 65536):
        raw = self.body(limit)
        return json.loads(raw.decode("utf-8")) if raw.strip() else {}

    def send(self, code: int, data: bytes = b"", ctype: str | None = None, headers: dict | None = None) -> None:
        h = self.h
        h.send_response(code)
        if ctype:
            h.send_header("Content-Type", ctype)
        for k, v in (headers or {}).items():
            h.send_header(k, v)
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        if self.method != "HEAD":
            h.wfile.write(data)

    def send_json(self, code: int, body=None, headers: dict | None = None) -> None:
        if body is None:
            return self.send(code, b"", None, headers)
        self.send(code, json.dumps(body).encode(), "application/json", headers)


class Router:
    def __init__(self):
        self.exact: dict[tuple[str, str], object] = {}
        self.prefixes: list[tuple[str, str, object]] = []

    def add(self, methods, path: str, fn, prefix: bool = False) -> None:
        for m in ([methods] if isinstance(methods, str) else methods):
            (self.prefixes.append((m, path, fn)) if prefix else self.exact.__setitem__((m, path), fn))

    def find(self, method: str, path: str):
        fn = self.exact.get((method, path))
        if fn:
            return fn, ""
        for m, p, f in self.prefixes:
            if m == method and path.startswith(p) and len(path) > len(p):
                return f, path[len(p):]
        return None, ""

    def dispatch(self, handler, method: str) -> None:
        req = Req(handler, method)
        fn, req.rest = self.find(method, req.path)
        if fn is None:
            return req.send_json(404, {"error": "not found"})
        try:
            fn(req)
        except (BrokenPipeError, ConnectionResetError):
            raise
        except ValueError as e:
            req.send_json(400, {"error": str(e)})
