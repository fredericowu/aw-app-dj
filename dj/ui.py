"""Static files of the operator window (card 06), served by the container behind the workspace guard.

Plain HTML, CSS and JavaScript, no build step. The page is shown in one workspace window as an iframe on the
API host, so the page, the stream and the JSON are the same origin and the session cookie authenticates all of
them. Only files directly under container/ui and container/ui/vendor are served; nothing is listed.

Served under /panel/, not /ui/: core reserves /api/apps/<slug>/ui/* for component-mode bundles and matches it before
the app's own routes, so /ui/ answered 404 on a real install (v0.3.0)."""
from __future__ import annotations

import os
from pathlib import Path

TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".svg": "image/svg+xml",
         ".png": "image/png", ".ico": "image/x-icon"}
ICONS = ("favicon.ico", "favicon.svg", "favicon-32.png", "apple-touch-icon.png")
LONG = "public, max-age=31536000, immutable"


def ui_dir() -> Path:
    for c in (os.environ.get("DJ_UI_DIR"), "/app/ui", str(Path(__file__).resolve().parent.parent / "container" / "ui")):
        if c and Path(c).is_dir():
            return Path(c)
    return Path("/app/ui")


def resolve(root: Path, rest: str) -> Path | None:
    """The file for /panel/<rest>, or None. One level of directory (vendor/) at most, no dotfiles, no traversal."""
    rel = rest.strip("/") or "index.html"
    parts = rel.split("/")
    if len(parts) > 2 or any(p in ("", ".", "..") or p.startswith(".") or "\\" in p or "\0" in p for p in parts):
        return None
    f = (root / rel)
    try:
        f = f.resolve()
        f.relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    return f if f.is_file() and f.suffix in TYPES else None


def register(router, root: Path | None = None) -> None:
    def serve(req):
        base = root or ui_dir()
        f = resolve(base, req.rest)
        if f is None:
            return req.send_json(404, {"error": "not found"})
        # Vendored libraries are pinned by file name, so they cache for good; the page revalidates every time.
        # The playlist is never served from here.
        hdr = {"Cache-Control": LONG if f.parent.name == "vendor" and f.suffix == ".js" else "no-cache"}
        req.send(200, f.read_bytes(), TYPES[f.suffix], hdr)

    def slash(req):
        req.send(301, b"", None, {"Location": req.raw_path.rstrip("/") + "/"})

    def onair(req):
        # #onairview (read-only broadcast page): files under container/ui/onair, same guard as the panel.
        base = (root or ui_dir()) / "onair"
        f = resolve(base, req.rest) if "/" not in req.rest.strip("/") else None
        if f is None:
            return req.send_json(404, {"error": "not found"})
        req.send(200, f.read_bytes(), TYPES[f.suffix], {"Cache-Control": "no-cache"})

    def icon(req):
        # Favicon set at the mount root (/api/apps/dj/favicon.ico ...): the same four files the pages link to.
        f = resolve(root or ui_dir(), req.path.lstrip("/"))
        if f is None:
            return req.send_json(404, {"error": "not found"})
        req.send(200, f.read_bytes(), TYPES[f.suffix], {"Cache-Control": "public, max-age=86400"})

    for name in ICONS:
        router.add(("GET", "HEAD"), "/" + name, icon)

    def redirect_root(req):
        # Relative Location, so the mount prefix is never dropped: from /api/apps/dj/ it resolves to
        # /api/apps/dj/panel/, and from /api/apps/dj (no slash, not stripped by norm) to the same.
        req.send(301, b"", None, {"Location": "panel/" if req.raw_path.endswith("/") else "dj/panel/"})

    router.add(("GET", "HEAD"), "/", redirect_root)
    router.add(("GET", "HEAD"), "/api/apps/dj", redirect_root)
    router.add(("GET", "HEAD"), "/panel", slash)
    router.add(("GET", "HEAD"), "/onair", slash)
    router.add(("GET", "HEAD"), "/onair/", onair)
    router.add(("GET", "HEAD"), "/onair/", onair, prefix=True)
    router.add(("GET", "HEAD"), "/panel/", serve)
    router.add(("GET", "HEAD"), "/panel/", serve, prefix=True)
