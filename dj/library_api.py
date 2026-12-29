"""Library read routes and operator clearance for the Agents FM window (card 06, slices A and B).

Every path is behind the workspace guard. Reads go through Library and RenderCache.peek/lookup only. Clear and
revoke are an operator's click, stricter than everything else: they need the identity header the edge proxy sets
from the verified session, refuse an API key (automation, not a person), and a clear is refused with 409 when no
passing cached render exists, because nobody can have heard the revision.

Delete of a single revision (POST .../revisions/<n>/delete) is an operator action too, with the same soft delete and queue guard.
Delete and restore of a song are operator actions in the same way. Delete is soft (see Library.soft_delete) and is
refused with 409 while the song is queued or on air. GET /library/songs hides deleted songs; ?deleted=1 lists only them.

Auto-clear (dj.autoclear) is switched only here, by the same operator check, at /library/auto-clear; reading the
switch and the per-revision pending reasons needs that same signed-in person. A revoke records the toolchain
fingerprint it was made under, so auto-clear does not clear that revision again until it re-renders under a new one.
"""
from __future__ import annotations

import json
import threading

from dj import autoclear, edits, scorecard, taste
from dj import library as libmod
from dj import preview as previewmod
from dj import rendercache, stationdb
from dj import waveform as wavemod

NOT_A_PERSON = ("", "unknown", "workspace-api-key")
TEXT_LIMIT = 256 * 1024
EDIT_BODY_LIMIT = 1024 * 1024
HIDDEN = ("revision.json", "renders.json")


def operator(req) -> str | None:
    """'user:<sub>' for a person's session, None for a missing header or an API key."""
    sub = (req.identity or "").strip()
    return None if sub in NOT_A_PERSON or len(sub) > 200 else f"user:{sub}"


def render_state(cached: dict | None, job: dict | None) -> dict:
    """One state per revision for the Library: queued, running, rendered (checks passed: only a passing render is
    cached), failed (with the reason and the limit that stopped it) or none."""
    if job and job["state"] in ("queued", "running"):
        state = job["state"]
    elif cached is not None:
        state = "rendered"
    elif job and job["state"] == "failed":
        state = "failed"
    else:
        state = "none"
    out = {"state": state, "job_id": job["id"] if job else None, "requested_by": job.get("requested_by") if job else None}
    if state == "failed":
        out.update(reason=job.get("reason"), limit_hit=job.get("limit_hit"))
    if cached is not None:
        out["checks"] = {"pass": True, "duration_s": cached.get("duration_s"), "loudness_lufs": cached.get("loudness_lufs")}
    return out


def scorecard_of(rc, sid: str, cached: dict | None) -> dict | None:
    """The scorecard stored with the cached render (render.json), or None when the render has none yet (backfill pending)."""
    if rc is None or cached is None:
        return None
    try:
        sc = json.loads((rc.renders / cached["path"] / f"{sid}.render.json").read_text()).get("scorecard")
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return sc if isinstance(sc, dict) else None


def scorecard_summary(sc: dict | None) -> dict | None:
    if sc is None:
        return None
    return {"score": sc.get("score"), "gates_pass": sc.get("gates_pass"), "failing": sc.get("failing", []),
            "analyzer_version": sc.get("analyzer_version"), "outdated": sc.get("analyzer_version") != scorecard.ANALYZER_VERSION}


def _revision_row(lib, rc, sid: str, rev: int, events: list, job: dict | None = None, ratings: dict | None = None, who: str | None = None) -> dict:
    info = lib.revision_info(sid, rev) or {}
    cached = rc.peek(sid, rev) if rc is not None else None
    evs = [e for e in events if e["revision"] == rev]
    last = evs[-1] if evs else None
    cleared = lib.is_cleared(sid, rev)
    auto = bool(cleared and last and last["by"] == autoclear.ACTOR)
    return {"revision": rev, "created_at": info.get("created_at"), "author": info.get("author"),
            "parent": info.get("parent"), "via": info.get("via"),
            "provenance_kind": (info.get("provenance") or {}).get("kind"),
            "borrowed_from": (info.get("provenance") or {}).get("borrowed_from") or [], "source_sha256": info.get("source_sha256"),
            "cleared": cleared, "cleared_by": last["by"] if cleared and last else None,
            "cleared_at": last["at"] if cleared and last else None,
            "revoked": bool(last and last["action"] == "revoke"),
            "auto_cleared": auto, "auto_clear_rule": last.get("rule") if auto else None,
            "rendered": cached is not None, "duration_s": cached.get("duration_s") if cached else None,
            "render": render_state(cached, job), "scorecard": scorecard_summary(scorecard_of(rc, sid, cached)),
            "rating": lib.rating_summary(sid, rev, who, doc=ratings)}


def _peak(lib, rc, sid: str, rev: int, cached: dict) -> float | None:
    """Sample peak (dBFS) of the cached render: renders.json under the current toolchain, else the cached render.json."""
    rec = lib.renders(sid, rev).get(rc.fingerprint) or {}
    if rec.get("peak_dbfs") is not None:
        return rec["peak_dbfs"]
    try:
        return json.loads((rc.renders / cached["path"] / f"{sid}.render.json").read_text()).get("peak_dbfs")
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _auto_view(lib, rc, sid: str, rev: int, row: dict, cfg: dict) -> None:
    """Operator view only: why a rendered, uncleared revision waits for a manual click (or that auto-clear may take it)."""
    if row["cleared"] or not row["rendered"]:
        row["pending_manual"] = False
        return
    v = autoclear.evaluate(lib, rc, sid, rev, cfg, verify_audio=False)
    row["auto_clear"] = v
    row["pending_manual"] = not v["eligible"]


class _LockedCache:
    """A RenderCache on a connection of its own for the HTTP threads, every call serialised. The station's connection belongs to
    its step thread: using it from request threads at once raised sqlite3.InterfaceError / IndexError on GET /library/songs."""

    def __init__(self, cache, base):
        self._cache, self._base, self._lock = cache, base, threading.RLock()

    def __getattr__(self, name):
        if self._cache is not self._base:
            self._cache.fingerprint = self._base.fingerprint      # one toolchain: the station's
        attr = getattr(self._cache, name)
        if not callable(attr):
            return attr

        def locked(*a, **kw):
            with self._lock:
                return attr(*a, **kw)
        return locked


def cache_getter(get_station):
    """A function returning the station's render cache on a connection of its own, for HTTP threads (None while the station is down)."""
    api_cache, api_lock = {}, threading.Lock()

    def rc():
        st = get_station()
        if st is None:
            return None
        with api_lock:
            got = api_cache.get("cache") if api_cache.get("base") is st.rc else None
            if got is None:
                base, path = st.rc, getattr(st, "_db_path", None)
                if path is None:
                    got = _LockedCache(base, base)       # a station without its own db path (offline drills): same connection, locked
                else:
                    got = _LockedCache(rendercache.RenderCache(stationdb.open_db(path), base.lib, image_id=base.image_id,
                                                               max_mb=base.max_bytes / 1048576, assets=base.assets, render_fn=base.render_fn), base)
                old = api_cache.get("cache")
                api_cache.update(base=st.rc, cache=got)
                if old is not None and old._cache is not old._base:
                    old._cache.conn.close()
        return got

    return rc


def register(router, get_lib, get_station, get_jobs=None) -> None:
    rc = cache_getter(get_station)

    def parse(req, tail: str = ""):
        """/library/songs/<id>/revisions/<n><tail> -> (sid, rev) or an error response already sent."""
        parts = req.rest.strip("/").split("/")
        try:
            if len(parts) < 3 or parts[1] != "revisions":
                raise ValueError("expected <song>/revisions/<n>")
            sid = libmod.check_slug(parts[0], "song id")
            rev = int(parts[2])
        except (ValueError, libmod.LibraryError) as e:
            req.send_json(400, {"error": str(e)})
            return None
        if rev not in get_lib().revisions(sid):
            req.send_json(404, {"error": "no such revision"})
            return None
        return sid, rev, parts[3:]

    def songs(req):
        lib, cache = get_lib(), rc()
        jobs = get_jobs() if get_jobs else None
        latest = jobs.latest_all() if jobs is not None else {}
        deleted = req.query.get("deleted", "") in ("1", "true")
        cfg = autoclear.settings(lib) if operator(req) and not deleted else None
        out, pending = [], 0
        for sid in (lib.deleted_song_ids() if deleted else lib.live_song_ids()):
            meta = lib.meta(sid) or {}
            events = lib.clearance_events(sid)
            rdoc = lib.ratings_doc(sid)
            rows = [_revision_row(lib, cache, sid, r, events, latest.get((sid, r)), rdoc, operator(req)) for r in lib.revisions(sid)]
            if cfg is not None:
                for row in rows:
                    _auto_view(lib, cache, sid, row["revision"], row, cfg)
                    pending += row["pending_manual"]
            row = {"id": sid, "title": meta.get("title"), "engine": meta.get("engine"),
                   "archived": bool(meta.get("archived")), "current_revision": meta.get("current_revision"),
                   "rotation": meta.get("rotation", True) is not False,
                   "rating": lib.song_rating(sid, rdoc), "revisions": rows}
            if deleted:
                row.update(deleted_at=meta.get("deleted_at"), deleted_by=meta.get("deleted_by"))
            out.append(row)
        doc = {"songs": out}
        if cfg is not None:
            doc["auto_clear"] = {"enabled": cfg["enabled"], "scope": cfg["scope"], "pending_manual": pending}
        req.send_json(200, doc, {"Cache-Control": "no-cache"})

    def song_state(req, action: str, sid: str):
        """POST /library/songs/<id>/delete | /restore, body {note}."""
        who = operator(req)
        if who is None:
            return req.send_json(403, {"error": f"{action} is an operator action: it needs a signed-in person, not an API key"})
        try:
            libmod.check_slug(sid, "song id")
        except libmod.LibraryError as e:
            return req.send_json(400, {"error": str(e)})
        body = req.json()
        note = body.get("note", "") if isinstance(body, dict) else ""
        if not isinstance(note, str):
            raise ValueError("note must be a string")
        st = get_station()
        if action == "delete":
            if st is None:          # nothing can tell whether it is queued or on air: refuse rather than guess
                return req.send_json(503, {"error": "station not running: cannot check the queue, try again shortly"})
            code, out = st.delete_song(sid, who, note[:500])
        elif st is not None:
            code, out = st.restore_song(sid, who, note[:500])
        else:
            lib = get_lib()
            if lib.meta(sid) is None:
                code, out = 404, {"error": "no such song"}
            elif not lib.is_deleted(sid):
                code, out = 409, {"error": "not_deleted"}
            else:
                lib.restore(sid, who, note[:500])
                code, out = 200, {"song_id": sid, "restored": True}
        req.send_json(code, out)

    def revision_delete(req):
        """POST /library/songs/<id>/revisions/<n>/delete, body {note}."""
        who = operator(req)
        if who is None:
            return req.send_json(403, {"error": "delete is an operator action: it needs a signed-in person, not an API key"})
        got = parse(req)
        if got is None:
            return
        sid, rev, _ = got
        body = req.json()
        note = body.get("note", "") if isinstance(body, dict) else ""
        if not isinstance(note, str):
            raise ValueError("note must be a string")
        st = get_station()
        if st is None:
            return req.send_json(503, {"error": "station not running: cannot check the queue, try again shortly"})
        code, out = st.delete_revision(sid, rev, who, note[:500])
        req.send_json(code, out)

    def files_of(d) -> list[dict]:
        out = []
        for p in sorted(d.rglob("*")):
            rel = p.relative_to(d).as_posix()
            if not p.is_file() or rel in HIDDEN or p.name.endswith(".tmp"):
                continue
            size, text = p.stat().st_size, None
            if size <= TEXT_LIMIT:
                try:
                    text = p.read_bytes().decode("utf-8")
                except UnicodeDecodeError:
                    text = None
            out.append({"name": rel, "size": size, "text": text})
        return out

    def revision_detail(req):
        got = parse(req)
        if got is None:
            return
        sid, rev, tail = got
        lib, cache = get_lib(), rc()
        if tail:
            return req.send_json(404, {"error": "not found"})
        d = lib.revision_dir(sid, rev)
        events = lib.clearance_events(sid)
        cached = cache.peek(sid, rev) if cache is not None else None
        jobs = get_jobs() if get_jobs else None
        job = jobs.latest(sid, rev) if jobs is not None else None
        summary = _revision_row(lib, cache, sid, rev, events, job, who=operator(req))
        if cached is not None and "checks" in summary["render"]:
            summary["render"]["checks"]["peak_dbfs"] = _peak(lib, cache, sid, rev, cached)
        if operator(req):
            _auto_view(lib, cache, sid, rev, summary, autoclear.settings(lib))
        req.send_json(200, {"song": json.loads((d / "song.json").read_text()),
                            "revision": lib.revision_info(sid, rev), "files": files_of(d),
                            "parent": (lib.revision_info(sid, rev) or {}).get("parent"),
                            "feedback": [l for l in lib.feedback_lines(sid) if l.get("revision") == rev],
                            "me": operator(req),
                            "renders": lib.renders(sid, rev), "summary": summary,
                            "scorecard": scorecard_of(cache, sid, cached),
                            "preview_available": cached is not None,
                            # identifies the audio behind Play: the UI reloads its <audio> when this changes
                            "render_token": str(cached.get("sha256") or "")[:16] if cached is not None else "",
                            # an older-toolchain render can be PLAYED but never counts for clearance or air
                            "older_render": bool(cached is None and cache is not None and cache.has_stale(sid, rev)),
                            "clearance": [e for e in events if e["revision"] == rev]},
                      {"Cache-Control": "no-cache"})

    def waveform(req):
        """About 1000 min/max buckets of the cached render, computed on the fly (nothing is written). Same lookup as preview."""
        got = parse(req)
        if got is None:
            return
        sid, rev, tail = got
        cache = rc()
        found = cache.lookup(sid, rev) if cache is not None else None
        stale = False
        if not found and cache is not None:
            found = cache.stale_lookup(sid, rev)
            stale = found is not None
        if not found or not found.get("path"):
            return req.send_json(404, {"error": "no cached render for this revision"})
        wav = found["path"]
        try:
            etag = '"' + str(found.get("sha256") or f"{wav.stat().st_mtime_ns:x}")[:16] + ("-old" if stale else "") + '-w"'
        except OSError:
            return req.send_json(404, {"error": "no cached render for this revision"})
        hdr = {"ETag": etag, "Cache-Control": "private, no-cache"}
        if etag in [t.strip().removeprefix("W/") for t in (req.h.headers.get("If-None-Match") or "").split(",")]:
            return req.send(304, b"", None, hdr)
        try:
            body = wavemod.peaks(wav)
        except Exception as e:                    # an unreadable WAV is the same answer as no render: the UI shows its hint
            return req.send_json(503, {"error": f"waveform unavailable: {type(e).__name__}"})
        body["older_toolchain"] = stale
        req.send_json(200, body, hdr)

    def preview(req):
        got = parse(req)
        if got is None:
            return
        sid, rev, tail = got
        cache = rc()
        found = cache.lookup(sid, rev) if cache is not None else None
        stale = False
        if not found and cache is not None:     # preview only: fall back to the newest older-toolchain render
            found = cache.stale_lookup(sid, rev)
            stale = found is not None
        if not found or not found.get("path"):
            return req.send_json(404, {"error": "no cached render for this revision"})
        try:
            f = previewmod.ensure(found["path"])
        except previewmod.PreviewError as e:
            return req.send_json(503, {"error": str(e)})
        # the URL is stable per revision but the audio behind it can change (re-render, new toolchain, older-toolchain
        # fallback replaced by a fresh render): revalidate every time, keyed on the audio hash (+ older-toolchain flag)
        etag = '"' + str(found.get("sha256") or f"{f.stat().st_mtime_ns:x}")[:16] + ("-old" if stale else "") + '"'
        previewmod.send_ranged(req, f, etag, {"X-Render-Older-Toolchain": "1"} if stale else None)

    def clearance(req, action: str):
        who = operator(req)
        if who is None:
            return req.send_json(403, {"error": "clearance is an operator action: it needs a signed-in person, not an API key"})
        got = parse(req)
        if got is None:
            return
        sid, rev, tail = got
        body = req.json()
        note = body.get("note", "") if isinstance(body, dict) else ""
        if not isinstance(note, str):
            raise ValueError("note must be a string")
        lib = get_lib()
        if action == "clear":
            cache = rc()
            found = cache.lookup(sid, rev) if cache is not None else None
            if found is None:
                return req.send_json(409, {"error": "no_render", "detail": "this revision has no passing cached render: "
                                           "render and listen to it before clearing it"})
            sc = (found.get("report") or {}).get("scorecard")
            if isinstance(sc, dict) and sc.get("gates_pass") is False:
                return req.send_json(409, {"error": "scorecard_gates", "failing": [f for f in sc.get("failing", []) if f.startswith("gate:")],
                                           "detail": "this revision fails the scorecard's hard gates: fix the song and render a new revision"})
            try:
                ev = lib.clear(sid, rev, who, note[:500])
            except libmod.ReverseNoLicence:
                return req.send_json(409, {"error": "reverse_no_licence",
                                           "detail": "this song re-creates someone else's audio and no licence was stated at "
                                                     "submission: it stays a private draft and cannot be cleared"})
        else:
            cache = rc()
            ev = lib.revoke(sid, rev, who, note[:500], extra={"fingerprint": cache.fingerprint} if cache is not None else None)
        req.send_json(200, {"event": ev, "cleared": lib.is_cleared(sid, rev)})

    def rating(req):
        """POST /library/songs/<id>/revisions/<n>/rating {stars: 1-5 | null}: the signed-in person's own rating of this revision."""
        who = operator(req)
        if who is None:
            return req.send_json(403, {"error": "rating is an operator action: it needs a signed-in person, not an API key"})
        got = parse(req)
        if got is None:
            return
        sid, rev, _ = got
        body = req.json()
        if not isinstance(body, dict) or "stars" not in body:
            return req.send_json(400, {"error": "body must be {\"stars\": 1-5 or null}"})
        try:
            out = get_lib().rate(sid, rev, who, body["stars"])
        except libmod.LibraryError as e:
            return req.send_json(400, {"error": str(e)})
        req.send_json(200, {"song_id": sid, "revision": rev, "rating": out, "song_rating": get_lib().song_rating(sid)})

    def save_revision(req):
        """POST /library/songs/<id>/revisions {parent, files, remove, params, seed, title, note}: save an edit as a NEW revision
        of the song (parent = the revision edited, not necessarily the latest). A signed-in person only."""
        who = operator(req)
        if who is None:
            return req.send_json(403, {"error": "editing is an operator action: it needs a signed-in person, not an API key"})
        parts = req.rest.strip("/").split("/")
        try:
            sid = libmod.check_slug(parts[0], "song id")
            body = req.json(EDIT_BODY_LIMIT)
            if not isinstance(body, dict):
                raise ValueError("expected an object")
            parent = body.get("parent")
            if isinstance(parent, bool) or not isinstance(parent, int):
                raise ValueError("parent must be the revision number being edited")
            out = edits.save_edit(get_lib(), get_jobs() if get_jobs else None, sid, parent, body.get("files"), body.get("remove"),
                                  body.get("params"), body.get("seed"), body.get("title"), body.get("note", ""),
                                  {"kind": "operator", "id": who}, body.get("borrowed_from"), body.get("tool"), body.get("inputs"))
        except libmod.LibraryError as e:
            return req.send_json(404 if "no such song" in str(e) or "no revision" in str(e) else 400, {"error": str(e)})
        except (ValueError, KeyError, TypeError) as e:
            return req.send_json(400, {"error": str(e) or type(e).__name__})
        req.send_json(201, out)

    def feedback_post(req):
        """POST /library/songs/<id>/revisions/<n>/feedback: {verdict, element?, t_start_s?, t_end_s?, note?} adds a label,
        {retract: <label id>} retracts one of your own. A signed-in person only."""
        who = operator(req)
        if who is None:
            return req.send_json(403, {"error": "feedback is an operator action: it needs a signed-in person, not an API key"})
        got = parse(req)
        if got is None:
            return
        sid, rev, _ = got
        body = req.json()
        if not isinstance(body, dict):
            return req.send_json(400, {"error": "expected an object"})
        lib = get_lib()
        try:
            if "retract" in body:
                line = lib.feedback_retract(sid, str(body["retract"]), who)
            else:
                line = lib.feedback_append(sid, rev, who, body.get("verdict"), body.get("element"), body.get("t_start_s"),
                                           body.get("t_end_s"), body.get("note"))
        except libmod.LibraryError as e:
            return req.send_json(400, {"error": str(e)})
        req.send_json(201, {"feedback": line})

    def feedback_get(req):
        """GET /library/feedback?song_id=&since=&format=json|jsonl: the labeled dataset (labels and retractions, oldest first)."""
        who = operator(req)
        if who is None:
            return req.send_json(403, {"error": "feedback is an operator action: it needs a signed-in person, not an API key"})
        sid = req.query.get("song_id") or None
        fmt = req.query.get("format", "json")
        if fmt not in ("json", "jsonl"):
            return req.send_json(400, {"error": "format must be json or jsonl"})
        try:
            if sid:
                libmod.check_slug(sid, "song id")
                if get_lib().meta(sid) is None:
                    return req.send_json(404, {"error": "no such song"})
            rows = get_lib().feedback(sid, req.query.get("since") or None)
        except libmod.LibraryError as e:
            return req.send_json(400, {"error": str(e)})
        if fmt == "jsonl":
            return req.send(200, "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows).encode(), "application/x-ndjson",
                            {"Cache-Control": "no-cache"})
        req.send_json(200, {"feedback": rows}, {"Cache-Control": "no-cache"})

    def taste_get(req):
        """GET /library/taste: what the operator likes, as counts only (no names, notes or titles). Read-only."""
        if operator(req) is None:
            return req.send_json(403, {"error": "the taste profile is an operator view: it needs a signed-in person, not an API key"})
        req.send_json(200, taste.profile(get_lib()), {"Cache-Control": "no-cache"})

    def render(req):
        got = parse(req)
        if got is None:
            return
        sid, rev, _ = got
        if get_lib().is_deleted(sid):
            return req.send_json(409, {"error": "deleted", "detail": f"{sid} is deleted: restore it before rendering"})
        jobs = get_jobs() if get_jobs else None
        if jobs is None:
            return req.send_json(503, {"error": "render jobs not running"})
        req.send_json(201, jobs.submit(sid, rev, f"user:{req.identity}"))

    def render_missing(req):
        """POST /library/render-missing {retry_failed?: true}: queue every playable revision that has no render under this
        toolchain (and, by default, every one whose last render failed). One serial worker renders them all."""
        jobs = get_jobs() if get_jobs else None
        if jobs is None:
            return req.send_json(503, {"error": "render jobs not running"})
        body = req.json() if req.method == "POST" else {}
        retry = body.get("retry_failed", True) is not False if isinstance(body, dict) else True
        out = jobs.render_missing(f"user:{req.identity}", retry_failed=retry, log=lambda t: None, explicit=True)
        req.send_json(201, {"enabled": out["enabled"], "queued": len(out["queued"]), "jobs": out["queued"], "cap_warning": out["cap_warning"]})

    def auto_clear(req):
        """GET: the switch, its change history and the pending-for-manual count. POST {enabled, scope, note}: change it.
        Both need a signed-in person: an API key, a missing identity or an agent gets 403, like Clear."""
        who = operator(req)
        if who is None:
            return req.send_json(403, {"error": "auto-clear is an operator setting: it needs a signed-in person, not an API key"})
        lib = get_lib()
        if req.method == "POST":
            body = req.json()
            if not isinstance(body, dict):
                return req.send_json(400, {"error": "expected an object"})
            try:
                with lib.lock():        # an omitted field keeps the latest committed value, not a stale read
                    cur = autoclear.settings(lib)
                    autoclear.set_settings(lib, body.get("enabled", cur["enabled"]), body.get("scope", cur["scope"]), who,
                                           body.get("note", ""))
            except ValueError as e:
                return req.send_json(400, {"error": str(e)})
        cfg, cache, pending = autoclear.settings(lib), rc(), 0
        for sid in lib.live_song_ids():
            events = lib.clearance_events(sid)
            for r in lib.revisions(sid):
                row = _revision_row(lib, cache, sid, r, events)
                _auto_view(lib, cache, sid, r, row, cfg)
                pending += row["pending_manual"]
        req.send_json(200, {**cfg, "pending_manual": pending, "history": autoclear.history(lib)[-20:]},
                      {"Cache-Control": "no-cache"})

    def post(req):
        got = req.rest.strip("/").split("/")
        if len(got) == 2 and got[1] in ("delete", "restore"):
            return song_state(req, got[1], got[0])
        if len(got) == 4 and got[3] == "delete":
            return revision_delete(req)
        if len(got) == 4 and got[3] in ("clear", "revoke"):
            return clearance(req, got[3])
        if len(got) == 4 and got[3] == "render":
            return render(req)
        if len(got) == 4 and got[3] == "rating":
            return rating(req)
        if len(got) == 4 and got[3] == "feedback":
            return feedback_post(req)
        if len(got) == 2 and got[1] == "revisions":
            return save_revision(req)
        req.send_json(404, {"error": "not found"})

    def job_view(j: dict) -> dict:
        return {k: j.get(k) for k in ("id", "song_id", "revision", "state", "reason", "limit_hit", "cache_hit", "sandboxed",
                                      "created_at", "started_at", "finished_at", "wall_time_s")}

    def renders(req):
        jobs = get_jobs() if get_jobs else None
        if jobs is None:
            return req.send_json(503, {"error": "render jobs not running"})
        if req.rest:
            try:
                j = jobs.get(int(req.rest.strip("/")))
            except ValueError:
                return req.send_json(400, {"error": "job id must be an integer"})
            return req.send_json(200 if j else 404, job_view(j) if j else {"error": "no such job"}, {"Cache-Control": "no-cache"})
        req.send_json(200, {"jobs": [job_view(j) for j in jobs.list_jobs(50)]}, {"Cache-Control": "no-cache"})

    def tools(req):
        lib = get_lib()
        parts = req.rest.strip("/").split("/") if req.rest else []
        if not parts:
            out = []
            for tid in lib.tool_ids():
                meta = lib.tool_meta(tid) or {}
                revs = []
                for r in lib.tool_revisions(tid):
                    info = lib.tool_revision_info(tid, r) or {}
                    revs.append({"revision": r, "created_at": info.get("created_at"), "author": info.get("author"),
                                 "note": info.get("note"), "source_sha256": info.get("source_sha256")})
                out.append({"id": tid, "title": meta.get("title"), "current_revision": meta.get("current_revision"), "revisions": revs})
            return req.send_json(200, {"tools": out}, {"Cache-Control": "no-cache"})
        try:
            if len(parts) != 3 or parts[1] != "revisions":
                raise ValueError("expected <tool>/revisions/<n>")
            tid, rev = libmod.check_slug(parts[0], "tool id"), int(parts[2])
        except (ValueError, libmod.LibraryError) as e:
            return req.send_json(400, {"error": str(e)})
        if rev not in lib.tool_revisions(tid):
            return req.send_json(404, {"error": "no such revision"})
        d = lib.tool_revision_dir(tid, rev)
        req.send_json(200, {"tool": json.loads((d / "tool.json").read_text()), "revision": lib.tool_revision_info(tid, rev),
                            "files": files_of(d)}, {"Cache-Control": "no-cache"})

    def notes(req):
        d = get_lib().root / "dj-notes"
        out = []
        for p in sorted(d.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True) if d.is_dir() else []:
            if libmod.SLUG_RE.match(p.stem):
                out.append({"session": p.stem, "text": p.read_text(errors="replace")[:TEXT_LIMIT],
                            "saved_at": libmod._iso(p.stat().st_mtime)})
        req.send_json(200, {"notes": out}, {"Cache-Control": "no-cache"})

    def get(req):
        parts = req.rest.strip("/").split("/")
        if len(parts) == 4 and parts[3] == "preview":
            return preview(req)
        if len(parts) == 4 and parts[3] == "waveform":
            return waveform(req)
        if len(parts) == 3:
            return revision_detail(req)
        req.send_json(404, {"error": "not found"})

    router.add("GET", "/library/songs", songs)
    router.add("POST", "/library/render-missing", render_missing)
    router.add(("GET", "POST"), "/library/auto-clear", auto_clear)
    router.add(("GET", "HEAD"), "/library/songs/", get, prefix=True)
    router.add("POST", "/library/songs/", post, prefix=True)
    router.add("GET", "/library/feedback", feedback_get)
    router.add("GET", "/library/taste", taste_get)
    router.add("GET", "/library/tools", tools)
    router.add("GET", "/library/tools/", tools, prefix=True)
    router.add("GET", "/library/notes", notes)
    router.add("GET", "/renders", renders)
    router.add("GET", "/renders/", renders, prefix=True)
