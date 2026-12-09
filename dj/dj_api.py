"""Browser contract of the DJ requests and chat (Agents FM 05; card 06 slice B consumes exactly this).
Paths are container-relative and sit behind the workspace guard like every other route."""
from __future__ import annotations


def register(router, get_requests) -> None:
    def need(req):
        r = get_requests()
        if r is None:
            req.send_json(503, {"error": "requests not running"})
        return r

    def _after(req) -> int:
        try:
            return int(req.query.get("after", "0"))
        except ValueError:
            raise ValueError("after must be an integer")

    def requests_post(req):
        rq = need(req)
        if rq is None:
            return
        body = req.json()
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
        ids = body.get("song_ids") or []
        if not isinstance(ids, list):
            raise ValueError("song_ids must be a list")
        r = rq.create(body.get("kind", "other"), body.get("text", ""), ids, f"user:{req.identity}")
        req.send_json(201, {"id": r["id"]})

    def requests_get(req):
        rq = need(req)
        if rq is not None:
            req.send_json(200, {"requests": rq.list_after(_after(req))}, {"Cache-Control": "no-cache"})

    def request_one(req):
        rq = need(req)
        if rq is None:
            return
        try:
            rid = int(req.rest)
        except ValueError:
            return req.send_json(400, {"error": "request id must be an integer"})
        r = rq.get(rid)
        req.send_json(200 if r else 404, r or {"error": "no such request"}, {"Cache-Control": "no-cache"})

    def chat_post(req):
        rq = need(req)
        if rq is None:
            return
        body = req.json()
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
        r = rq.chat(body.get("text", ""), f"user:{req.identity}")
        req.send_json(201, {"id": r["id"]})

    def chat_get(req):
        rq = need(req)
        if rq is not None:
            req.send_json(200, {"messages": rq.chat_after(_after(req))}, {"Cache-Control": "no-cache"})

    def status(req):
        rq = need(req)
        if rq is not None:
            req.send_json(200, rq.status(), {"Cache-Control": "no-cache"})

    def check(req):
        rq = get_requests()
        req.send_json(200, rq.check() if rq else {"ok": False, "error": "requests not running"})

    router.add("POST", "/requests", requests_post)
    router.add("GET", "/requests", requests_get)
    router.add("GET", "/requests/", request_one, prefix=True)
    router.add("POST", "/chat", chat_post)
    router.add("GET", "/chat", chat_get)
    router.add("GET", "/dj/status", status)
    router.add("GET", "/dj/check", check)
