"""Routes of the editor's "Try it" (dj.drafts): POST /drafts, GET /drafts/<id>, GET /drafts/<id>/audio, GET /drafts/<id>/waveform.

Every route needs a signed-in person (the same check as saving an edit); an API key gets 403. Nothing here is an agent tool."""
from __future__ import annotations

from dj import library as libmod
from dj import preview as previewmod
from dj import waveform as wavemod
from dj.library_api import EDIT_BODY_LIMIT, operator

NO_CACHE = {"Cache-Control": "no-cache"}


def register(router, get_drafts) -> None:
    def person(req):
        if operator(req) is None:
            req.send_json(403, {"error": "Try is an operator action: it needs a signed-in person, not an API key"})
            return False
        return True

    def drafts_or_503(req):
        dr = get_drafts()
        if dr is None:
            req.send_json(503, {"error": "drafts are not running"})
        return dr

    def post(req):
        if not person(req):
            return
        dr = drafts_or_503(req)
        if dr is None:
            return
        try:
            body = req.json(EDIT_BODY_LIMIT)
            if not isinstance(body, dict):
                raise ValueError("expected an object")
            sid = libmod.check_slug(body.get("song_id"), "song id") if isinstance(body.get("song_id"), str) else None
            if sid is None:
                raise ValueError("song_id must be the song being edited")
            parent = body.get("parent")
            if isinstance(parent, bool) or not isinstance(parent, int):
                raise ValueError("parent must be the revision number being edited")
            out = dr.submit(sid, parent, body.get("files"), body.get("remove"), body.get("params"), body.get("seed"))
        except libmod.LibraryError as e:
            return req.send_json(404 if "no such song" in str(e) or "no revision" in str(e) else 400, {"error": str(e)})
        except (ValueError, KeyError, TypeError) as e:
            return req.send_json(400, {"error": str(e) or type(e).__name__})
        req.send_json(202, {"draft_id": out["draft_id"], "state": out["state"]}, NO_CACHE)

    def get(req):
        if not person(req):
            return
        dr = drafts_or_503(req)
        if dr is None:
            return
        parts = req.rest.strip("/").split("/")
        did = parts[0]
        if len(parts) > 2 or (len(parts) == 2 and parts[1] not in ("audio", "waveform")):
            return req.send_json(404, {"error": "not found"})
        if len(parts) == 1:
            st = dr.get(did)
            if st is None:
                return req.send_json(404, {"error": "no such draft: it expired or was replaced"})
            return req.send_json(200, st, NO_CACHE)
        if parts[1] == "waveform":
            return waveform(req, dr, did)
        f = dr.audio_path(did)
        if f is None or not f.is_file():
            return req.send_json(404, {"error": "no audio for this draft"})
        previewmod.send_ranged(req, f, '"' + did + f'-{f.stat().st_mtime_ns:x}"')

    def waveform(req, dr, did):
        """Min/max buckets of the draft's WAV, computed on the fly: read-only, nothing is written (same format as the library's)."""
        f = dr.wav_path(did)
        try:
            etag = '"' + did + f'-{f.stat().st_mtime_ns:x}-w"' if f is not None else None
        except OSError:
            etag = None
        if etag is None:
            return req.send_json(404, {"error": "no waveform for this draft: it expired or is not ready"})
        hdr = {"ETag": etag, "Cache-Control": "private, no-cache"}
        if etag in [t.strip().removeprefix("W/") for t in (req.h.headers.get("If-None-Match") or "").split(",")]:
            return req.send(304, b"", None, hdr)
        try:
            body = wavemod.peaks(f)
        except FileNotFoundError:                 # swept between the lookup and the read
            return req.send_json(404, {"error": "no waveform for this draft: it expired or is not ready"})
        except Exception as e:
            return req.send_json(503, {"error": f"waveform unavailable: {type(e).__name__}"})
        req.send_json(200, body, hdr)

    router.add("POST", "/drafts", post)
    router.add("GET", "/drafts/", get, prefix=True)
