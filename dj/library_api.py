"""Library read routes and operator clearance for the Agents FM window (card 06, slices A and B).

Every path is behind the workspace guard. Reads go through Library and RenderCache.peek/lookup only. Clear and
revoke are an operator's click, stricter than everything else: they need the identity header the edge proxy sets
from the verified session, refuse an API key (automation, not a person), and a clear is refused with 409 when no
passing cached render exists, because nobody can have heard the revision.

Delete and restore of a song are operator actions in the same way. Delete is soft (see Library.soft_delete) and is
refused with 409 while the song is queued or on air. GET /library/songs hides deleted songs; ?deleted=1 lists only them.
"""
from __future__ import annotations

import json

from dj import library as libmod
from dj import preview as previewmod

NOT_A_PERSON = ("", "unknown", "workspace-api-key")
TEXT_LIMIT = 256 * 1024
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


def _revision_row(lib, rc, sid: str, rev: int, events: list, job: dict | None = None) -> dict:
    info = lib.revision_info(sid, rev) or {}
    cached = rc.peek(sid, rev) if rc is not None else None
    evs = [e for e in events if e["revision"] == rev]
    last = evs[-1] if evs else None
    cleared = lib.is_cleared(sid, rev)
    return {"revision": rev, "created_at": info.get("created_at"), "author": info.get("author"),
            "provenance_kind": (info.get("provenance") or {}).get("kind"), "source_sha256": info.get("source_sha256"),
            "cleared": cleared, "cleared_by": last["by"] if cleared and last else None,
            "cleared_at": last["at"] if cleared and last else None,
            "revoked": bool(last and last["action"] == "revoke"),
            "rendered": cached is not None, "duration_s": cached.get("duration_s") if cached else None,
            "render": render_state(cached, job)}


def register(router, get_lib, get_station, get_jobs=None) -> None:
    def rc():
        st = get_station()
        return st.rc if st is not None else None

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
        out = []
        for sid in (lib.deleted_song_ids() if deleted else lib.live_song_ids()):
            meta = lib.meta(sid) or {}
            events = lib.clearance_events(sid)
            row = {"id": sid, "title": meta.get("title"), "engine": meta.get("engine"),
                   "archived": bool(meta.get("archived")), "current_revision": meta.get("current_revision"),
                   "revisions": [_revision_row(lib, cache, sid, r, events, latest.get((sid, r))) for r in lib.revisions(sid)]}
            if deleted:
                row.update(deleted_at=meta.get("deleted_at"), deleted_by=meta.get("deleted_by"))
            out.append(row)
        req.send_json(200, {"songs": out}, {"Cache-Control": "no-cache"})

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
        req.send_json(200, {"song": json.loads((d / "song.json").read_text()),
                            "revision": lib.revision_info(sid, rev), "files": files_of(d),
                            "renders": lib.renders(sid, rev), "summary": _revision_row(lib, cache, sid, rev, events, job),
                            "preview_available": cached is not None,
                            "clearance": [e for e in events if e["revision"] == rev]},
                      {"Cache-Control": "no-cache"})

    def preview(req):
        got = parse(req)
        if got is None:
            return
        sid, rev, tail = got
        cache = rc()
        found = cache.lookup(sid, rev) if cache is not None else None
        if not found or not found.get("path"):
            return req.send_json(404, {"error": "no cached render for this revision"})
        try:
            f = previewmod.ensure(found["path"])
        except previewmod.PreviewError as e:
            return req.send_json(503, {"error": str(e)})
        size = f.stat().st_size
        rng = previewmod.parse_range(req.h.headers.get("Range"), size)
        hdr = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=300"}
        if rng == "bad":
            return req.send(416, b"", None, dict(hdr, **{"Content-Range": f"bytes */{size}"}))
        if rng is None:
            return req.send(200, f.read_bytes(), "audio/mp4", hdr)
        a, b = rng
        with open(f, "rb") as fh:
            fh.seek(a)
            data = fh.read(b - a + 1)
        req.send(206, data, "audio/mp4", dict(hdr, **{"Content-Range": f"bytes {a}-{b}/{size}"}))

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
            if cache is None or cache.lookup(sid, rev) is None:
                return req.send_json(409, {"error": "no_render", "detail": "this revision has no passing cached render: "
                                           "render and listen to it before clearing it"})
            ev = lib.clear(sid, rev, who, note[:500])
        else:
            ev = lib.revoke(sid, rev, who, note[:500])
        req.send_json(200, {"event": ev, "cleared": lib.is_cleared(sid, rev)})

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

    def post(req):
        got = req.rest.strip("/").split("/")
        if len(got) == 2 and got[1] in ("delete", "restore"):
            return song_state(req, got[1], got[0])
        if len(got) == 4 and got[3] in ("clear", "revoke"):
            return clearance(req, got[3])
        if len(got) == 4 and got[3] == "render":
            return render(req)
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
        if len(parts) == 3:
            return revision_detail(req)
        req.send_json(404, {"error": "not found"})

    router.add("GET", "/library/songs", songs)
    router.add(("GET", "HEAD"), "/library/songs/", get, prefix=True)
    router.add("POST", "/library/songs/", post, prefix=True)
    router.add("GET", "/library/tools", tools)
    router.add("GET", "/library/tools/", tools, prefix=True)
    router.add("GET", "/library/notes", notes)
    router.add("GET", "/renders", renders)
    router.add("GET", "/renders/", renders, prefix=True)
