"""Browser contract of the song editor's chat (card 4445bf3b P2). Paths are container-relative and sit behind the workspace guard
like every other route; posting a message is an operator action (a signed-in person, never an API key)."""
from __future__ import annotations

import socket

from dj import library as libmod
from dj.library_api import operator

MCP_PORT = 8082


def mcp_up(port: int = MCP_PORT, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.0):
            return True
    except OSError:
        return False


def register(router, get_chat, mcp_probe=mcp_up) -> None:
    def need(req):
        c = get_chat()
        if c is None:
            req.send_json(503, {"error": "editor chat not running"})
        return c

    def song_of(req):
        parts = req.rest.strip("/").split("/")
        if len(parts) != 2 or parts[1] != "chat":
            req.send_json(404, {"error": "not found"})
            return None
        try:
            return libmod.check_slug(parts[0], "song id")
        except libmod.LibraryError as e:
            req.send_json(400, {"error": str(e)})
            return None

    def chat_post(req):
        who = operator(req)
        if who is None:
            return req.send_json(403, {"error": "the editor chat is an operator action: it needs a signed-in person, not an API key"})
        c, sid = need(req), song_of(req)
        if c is None or sid is None:
            return
        body = req.json()
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
        try:
            r = c.post(sid, body.get("text", ""), body.get("base_revision"), who)
        except libmod.LibraryError as e:
            return req.send_json(404, {"error": str(e)})
        req.send_json(201, r)

    def chat_get(req):
        c, sid = need(req), song_of(req)
        if c is None or sid is None:
            return
        try:
            after = int(req.query.get("after", "0"))
        except ValueError:
            raise ValueError("after must be an integer")
        req.send_json(200, {"messages": c.messages(sid, after), "status": c.status()}, {"Cache-Control": "no-cache"})

    def status(req):
        c = need(req)
        if c is not None:
            req.send_json(200, {**c.status(), "mcp": mcp_probe()}, {"Cache-Control": "no-cache"})

    def check(req):
        c = get_chat()
        if c is None:
            return req.send_json(200, {"ok": False, "error": "editor chat not running"})
        r, up = c.check(), mcp_probe()
        r["mcp"] = up
        if not up:
            r["ok"], r["error"] = False, "the editor MCP server (port 8082) is not answering"
        req.send_json(200, r, {"Cache-Control": "no-cache"})

    router.add("GET", "/editor/status", status)
    router.add("GET", "/editor/check", check)
    router.add("GET", "/editor/songs/", chat_get, prefix=True)
    router.add("POST", "/editor/songs/", chat_post, prefix=True)
