"""Routes of the station (Agents FM 03). Every path is behind the workspace guard: none is in public_paths."""
from __future__ import annotations

from dj import hls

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

    router.add(("GET", "HEAD"), "/live.m3u8", playlist)
    router.add(("GET", "HEAD"), "/segment", segment)
    router.add("GET", "/now-playing", now_playing)
    router.add("GET", "/station", station)
    router.add("GET", "/station/check", check)
