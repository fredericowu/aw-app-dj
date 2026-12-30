"""Browser contract of the song editor's band mutes (card 4455bf3b S3). The routes are pure text transforms (dj.visual): no library,
no job, no disk. Signed-in person only; saving the result is the ordinary POST /library/songs/<id>/revisions."""
from __future__ import annotations

from dj import visual
from dj.library_api import EDIT_BODY_LIMIT, operator


def register(router) -> None:
    def parse(req):
        if not operator(req):
            req.send_json(403, {"error": "band mutes are an operator action: it needs a signed-in person, not an API key"})
            return None
        try:
            body = req.json(EDIT_BODY_LIMIT)
            if not isinstance(body, dict):
                raise ValueError("expected an object")
            engine, entry, text = body.get("engine"), body.get("entry"), body.get("text")
            if not isinstance(engine, str) or not isinstance(entry, str) or not isinstance(text, str):
                raise ValueError("engine, entry and text must be strings")
            if len(text.encode("utf-8")) > EDIT_BODY_LIMIT:
                raise ValueError("text is too large")
        except (ValueError, UnicodeDecodeError) as e:
            req.send_json(400, {"error": str(e) or "bad request"})
            return None
        return engine, entry, text, body

    def inspect(req):
        p = parse(req)
        if p:
            req.send_json(200, visual.inspect(p[0], p[1], p[2]), {"Cache-Control": "no-store"})

    def transform(req):
        p = parse(req)
        if not p:
            return
        engine, entry, text, body = p
        try:
            out = visual.transform(engine, entry, text, body.get("bands"))
        except visual.Unsupported as e:
            return req.send_json(422, {"error": str(e)})
        req.send_json(200, {"text": out, **visual.inspect(engine, entry, out)}, {"Cache-Control": "no-store"})

    def lanes_inspect(req):
        p = parse(req)
        if p:
            req.send_json(200, visual.lanes_inspect(p[0], p[1], p[2]), {"Cache-Control": "no-store"})

    def lanes_transform(req):
        p = parse(req)
        if not p:
            return
        engine, entry, text, body = p
        try:
            out = visual.lanes_transform(engine, entry, text, body.get("muted"))
        except visual.Unsupported as e:
            return req.send_json(422, {"error": str(e)})
        req.send_json(200, {"text": out, **visual.lanes_inspect(engine, entry, out)}, {"Cache-Control": "no-store"})

    router.add("POST", "/visual/inspect", inspect)
    router.add("POST", "/visual/lanes/inspect", lanes_inspect)
    router.add("POST", "/visual/lanes/transform", lanes_transform)
    router.add("POST", "/visual/transform", transform)
