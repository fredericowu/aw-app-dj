"""Routes of the station (Agents FM 03). Every path is behind the workspace guard: none is in public_paths.

One exception: /now-playing is a manifest local_path (routes:local), readable without identity only from
core loopback (127.0.0.1) so the Office server can read the label. Titles and engine only; never add private fields."""
from __future__ import annotations

from dj import hls
from dj import library as libmod

M3U8 = "application/vnd.apple.mpegurl"


def register(router, get_station) -> None:
    def need(req):
        st = get_station()
        if st is None:
            req.send_json(503, {"error": "station not running"})
        return st

    def playlist(req):
        st = need(req)
        if st is None:
            return
        try:
            text = (st.sink.dir / hls.PLAYLIST).read_text()
        except OSError:
            return req.send_json(404, {"error": "no playlist yet"}, {"Cache-Control": "no-cache"})
        req.send(200, hls.rewrite_playlist(text).encode(), M3U8, {"Cache-Control": "no-cache"})

    def segment(req):
        st = need(req)
        if st is None:
            return
        try:
            n = int(req.query.get("n", ""))
            if n < 0:
                raise ValueError
        except ValueError:
            return req.send_json(400, {"error": "n must be a non-negative integer"})
        try:
            data = hls.segment_path(st.sink.dir, n).read_bytes()
        except OSError:
            return req.send_json(404, {"error": "no such segment"})
        req.send(200, data, "video/mp2t", {"Cache-Control": "max-age=30"})

    def now_playing(req):
        st = need(req)
        if st is not None:
            req.send_json(200, st.now_playing(), {"Cache-Control": "no-cache"})

    def station(req):
        st = need(req)
        if st is not None:
            req.send_json(200, st.snapshot(), {"Cache-Control": "no-cache"})

    def check(req):
        st = get_station()
        req.send_json(200, st.check() if st else {"ok": False, "error": "station not running"})

    def queue_get(req):
        st = need(req)
        if st is not None:
            req.send_json(200, {"queue": st.queue_view()}, {"Cache-Control": "no-cache"})

    def queue_post(req):
        st = need(req)
        if st is None:
            return
        body = req.json()
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
        if body.get("position", "end") not in ("next", "end"):
            raise ValueError("position must be next or end")
        if body.get("crossfade_s") not in (None, ""):
            float(body["crossfade_s"])
        r = st.enqueue(body.get("song_id"), body.get("revision"), body.get("position", "end"), body.get("crossfade_s"),
                       f"user:{req.identity}")
        req.send_json(409 if "error" in r else 201, r)

    def queue_delete(req):
        st = need(req)
        if st is None:
            return
        try:
            qid = int(req.rest)
        except ValueError:
            return req.send_json(400, {"error": "queue id must be an integer"})
        code, body = st.remove(qid)
        req.send_json(code, body)

    def lineup(req):
        st = need(req)
        if st is None:
            return
        body = req.json()
        slug = body.get("slug") if isinstance(body, dict) else None
        if not isinstance(slug, str):
            raise ValueError("slug is required")
        try:
            r = st.enqueue_lineup(slug, f"user:{req.identity}")
        except libmod.LibraryError as e:
            raise ValueError(str(e))
        req.send_json(404 if r is None else 201, r or {"error": "no such lineup"})

    def activity(req):
        st = need(req)
        if st is None:
            return
        try:
            after = int(req.query.get("after", "0"))
        except ValueError:
            return req.send_json(400, {"error": "after must be an integer"})
        req.send_json(200, {"events": st.activity_since(after)}, {"Cache-Control": "no-cache"})

    router.add("GET", "/queue", queue_get)
    router.add("POST", "/queue", queue_post)
    router.add("DELETE", "/queue/", queue_delete, prefix=True)
    router.add("POST", "/queue/lineup", lineup)
    router.add("GET", "/activity", activity)
    router.add(("GET", "HEAD"), "/live.m3u8", playlist)
    router.add(("GET", "HEAD"), "/segment", segment)
    router.add("GET", "/now-playing", now_playing)
    router.add("GET", "/station", station)
    router.add("GET", "/station/check", check)
