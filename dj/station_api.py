"""Routes of the station (Agents FM 03). Every path is behind the workspace guard: none is in public_paths.

Reordering the queue, queueing or saving a lineup and editing the fallback rotation are operator actions: they need
a signed-in person (library_api.operator), never an API key. Adding (POST /queue) and removing keep their old rules.

One exception: /now-playing is a manifest local_path (routes:local), readable without identity only from
core loopback (127.0.0.1) so the Office server can read the label. Titles and engine only; never add private fields."""
from __future__ import annotations

from dj import hls
from dj import library as libmod
from dj.library_api import operator

LINEUP_MAX = 50

M3U8 = "application/vnd.apple.mpegurl"


def register(router, get_station, get_lib) -> None:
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

    def refuse(req, what: str) -> bool:
        if operator(req) is None:
            req.send_json(403, {"error": f"{what} is an operator action: it needs a signed-in person, not an API key"})
            return True
        return False

    def queue_move(req):
        """POST /queue/<id>/move {to}: position among the queued items, 0 = first after anything locked."""
        if refuse(req, "reordering the queue"):
            return
        st = need(req)
        if st is None:
            return
        parts = req.rest.strip("/").split("/")
        if len(parts) != 2 or parts[1] != "move":
            return req.send_json(404, {"error": "not found"})
        try:
            qid = int(parts[0])
        except ValueError:
            return req.send_json(400, {"error": "queue id must be an integer"})
        body = req.json()
        to = body.get("to") if isinstance(body, dict) else None
        if isinstance(to, bool) or not isinstance(to, int):
            raise ValueError("to must be an integer position")
        code, out = st.move(qid, to, operator(req))
        req.send_json(code, out)

    def lineups_get(req):
        lib = get_lib()
        out = []
        for slug in lib.lineup_slugs():
            doc = lib.load_lineup(slug) or {}
            es = []
            for e in doc.get("entries", []):
                meta = lib.meta(e.get("song_id")) or {}
                es.append({**e, "title": meta.get("title"), "deleted": bool(meta.get("deleted_at")),
                           "cleared": bool(meta) and lib.is_cleared(e["song_id"], e["revision"])})
            out.append({"slug": slug, "name": doc.get("name") or slug, "author": doc.get("author"),
                        "updated": doc.get("updated"), "entries": es})
        req.send_json(200, {"lineups": out}, {"Cache-Control": "no-cache"})

    def lineups_post(req):
        """POST /lineups {slug, name, entries:[{song_id, revision, crossfade_s}]}: save (or replace) a named lineup.
        Saving changes nothing on air; only cleared entries are ever queued from it."""
        who = operator(req)
        if refuse(req, "saving a lineup"):
            return
        body = req.json()
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
        slug, name, entries = body.get("slug"), body.get("name"), body.get("entries")
        if not isinstance(slug, str) or not isinstance(name, str) or not name.strip():
            raise ValueError("slug and name are required")
        if not isinstance(entries, list) or not entries or len(entries) > LINEUP_MAX:
            raise ValueError(f"entries must be a list of 1 to {LINEUP_MAX} items")
        lib = get_lib()
        try:
            for e in entries:
                if not isinstance(e, dict) or not isinstance(e.get("song_id"), str) or lib.meta(e["song_id"]) is None:
                    raise libmod.LibraryError("every entry needs the song_id of an existing song")
            doc = lib.save_lineup(slug, name.strip()[:120], who, entries)
        except (libmod.LibraryError, KeyError, TypeError) as e:
            raise ValueError(str(e))
        req.send_json(201, {"slug": slug, **doc})

    def rotation_get(req):
        st = need(req)
        if st is not None:
            req.send_json(200, st.rotation_view(), {"Cache-Control": "no-cache"})

    def rotation_post(req):
        """POST /station/rotation {song_id, include, note}: keep a song in, or take it out of, the fallback rotation."""
        who = operator(req)
        if refuse(req, "editing the rotation"):
            return
        st = need(req)
        if st is None:
            return
        body = req.json()
        if not isinstance(body, dict) or not isinstance(body.get("include"), bool):
            raise ValueError("include must be true or false")
        note = body.get("note", "")
        if not isinstance(note, str):
            raise ValueError("note must be a string")
        try:
            sid = libmod.check_slug(body.get("song_id") or "", "song id")
        except libmod.LibraryError as e:
            raise ValueError(str(e))
        code, out = st.set_rotation(sid, body["include"], who, note[:500])
        req.send_json(code, out)

    def lineup(req):
        if refuse(req, "queueing a lineup"):
            return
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
    router.add("POST", "/queue/", queue_move, prefix=True)
    router.add("GET", "/lineups", lineups_get)
    router.add("POST", "/lineups", lineups_post)
    router.add("GET", "/station/rotation", rotation_get)
    router.add("POST", "/station/rotation", rotation_post)
    router.add("GET", "/activity", activity)
    router.add(("GET", "HEAD"), "/live.m3u8", playlist)
    router.add(("GET", "HEAD"), "/segment", segment)
    router.add("GET", "/now-playing", now_playing)
    router.add("GET", "/station", station)
    router.add("GET", "/station/check", check)
