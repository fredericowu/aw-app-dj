"""The DJ agent's tools: thin wrappers over the same in-process functions the UI routes use.

Deliberately absent: anything that clears or revokes a revision, restores a song, touches the mirror credential or
runs code outside a render job. delete_song / delete_revision exist because an unplayable or test song must be able to go;
they are soft (an operator restores), refuse anything queued or on air, and refuse cleared items unless force=true. Clearance is an operator click in the UI. Port 8081 is reachable from
the app network and the caller headers can be forged there, so a tool must never be something only an
operator should do. Each public method takes a Caller first (set from the gateway's x-aw-caller-*
headers); mcp_server.py exposes every method listed in TOOLS without that argument.

No `from __future__ import annotations` here: the MCP SDK builds each tool's schema from the real
annotations of these methods.
"""
import hashlib
from datetime import datetime, timezone
import re
from dataclasses import dataclass
from pathlib import Path

from dj import knowledge
from dj import library as libmod
from dj.engines import DEFAULT_STRUDEL_SECONDS

MAX_FILES_BYTES = 512 * 1024
MAX_SOURCE_BYTES = 256 * 1024
WAIT_MAX_S = 120
ENGINES = ("csound", "python", "scsynth", "sonicpi", "strudel")
ENTRY_SUFFIX = {"csound": ".csd", "strudel": ".js", "sonicpi": ".rb"}
NOT_CLEARED = "not_cleared"
NOT_CLEARED_MSG = "That revision is not cleared for air. Ask the operator to clear it in Library."
DELETED = "deleted"
DELETED_MSG = "The operator deleted that song. It cannot be queued, rendered, lined up or used as an input; only an operator can restore it."


@dataclass
class Caller:
    slug: str = "dj"
    run_id: str = ""

    @property
    def author(self) -> dict:
        return {"kind": "agent", "slug": self.slug or "dj", "run_id": self.run_id or "unknown"}

    @property
    def tag(self) -> str:
        return f"dj:{self.run_id or 'unknown'}"


def slugify(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:48].strip("-")
    return s or "song"


def _files(files) -> dict:
    if not isinstance(files, dict) or not files:
        raise ValueError("files must be a non-empty object of file name to text")
    out, total = {}, 0
    for name, text in files.items():
        if not isinstance(name, str) or not isinstance(text, str):
            raise ValueError("files must map file names to text")
        data = text.encode()
        total += len(data)
        out[name] = data
    if total > MAX_FILES_BYTES:
        raise ValueError(f"files are larger than {MAX_FILES_BYTES // 1024} KB in total")
    return out


def _entry(engine: str, files: dict, entry) -> str:
    if entry:
        return str(entry)
    if "song.py" in files and engine in ("python", "scsynth"):
        return "song.py"
    suf = ENTRY_SUFFIX.get(engine, ".py")
    found = sorted(n for n in files if n.endswith(suf))
    if not found:
        raise ValueError(f"no {suf} file among the files: say which one is the entry")
    return found[0]


def _provenance(p, inherited: bool = False) -> dict:
    """declared: which of kind / licence the caller actually supplied (auto-clear trusts only those, never a default).
    An inherited provenance keeps the earlier revision's own list; one from before the list existed declares nothing."""
    if not isinstance(p, dict):
        p = {}
    declared = ([f for f in (p.get("declared") or []) if f in ("kind", "licence")] if inherited
                else [f for f in ("kind", "licence") if p.get(f) not in (None, "")])
    return {"kind": p.get("kind", "original"), "source_url": p.get("source_url"), "licence": p.get("licence", "CC0-1.0"),
            "notes": str(p.get("notes", ""))[:1000], "declared": declared}


class DjTools:
    def __init__(self, lib, station, jobs, requests, reverse=None):
        self.lib, self.station, self.jobs, self.requests, self.reverse = lib, station, jobs, requests, reverse

    # -- station ---------------------------------------------------------------
    def get_station(self, caller: Caller) -> dict:
        """What is on air, what is next, the queue and the rotation size."""
        return self.station.snapshot()

    def get_activity(self, caller: Caller, after: int = 0) -> dict:
        """Station activity events with id greater than `after`."""
        return {"events": self.station.activity_since(int(after))}

    def queue_song(self, caller: Caller, song_id: str, revision: int | None = None, position: str = "end",
                   crossfade_s: float | None = None) -> dict:
        """Queue a CLEARED revision (position next or end). An uncleared revision is refused: only an operator clears."""
        if position not in ("next", "end"):
            raise ValueError("position must be next or end")
        r = self.station.enqueue(song_id, revision, position, crossfade_s, caller.tag)
        if r.get("error") == NOT_CLEARED:
            r["message"] = NOT_CLEARED_MSG
        elif r.get("error") == DELETED:
            r["message"] = DELETED_MSG
        return r

    def queue_lineup(self, caller: Caller, slug: str) -> dict:
        """Queue every cleared entry of a saved lineup, with its crossfades. Uncleared entries are skipped and listed."""
        r = self.station.enqueue_lineup(slug, caller.tag)
        return r if r is not None else {"error": "no_such_lineup"}

    def save_lineup(self, caller: Caller, slug: str, name: str, entries: list[dict]) -> dict:
        """Save a lineup: entries are {song_id, revision, crossfade_s}. Any revision may be saved; only cleared ones air."""
        if not isinstance(entries, list) or not entries or len(entries) > 50:
            raise ValueError("entries must be a list of 1 to 50 items")
        doc = self.lib.save_lineup(slug, name, caller.tag, entries)
        return {"slug": slug, **doc}

    def remove_from_queue(self, caller: Caller, id: int) -> dict:
        """Remove a queued (not yet locked) item."""
        code, body = self.station.remove(int(id))
        return body if code == 200 else {**body, "status": code}

    # -- library ----------------------------------------------------------------
    def list_songs(self, caller: Caller, include_deleted: bool = False) -> dict:
        """Every song with its current revision, engine and which revisions are cleared. Songs an operator deleted
        are left out unless include_deleted is true (they cannot be queued, lined up or used as inputs)."""
        out = []
        for sid in (self.lib.song_ids() if include_deleted else self.lib.live_song_ids()):
            m = self.lib.meta(sid) or {}
            revs = self.lib.revisions(sid)
            row = {"id": sid, "title": m.get("title"), "engine": m.get("engine"), "current_revision": m.get("current_revision"),
                   "cleared_revisions": [r for r in revs if self.lib.is_cleared(sid, r)], "revisions": revs}
            if m.get("deleted_at"):
                row["deleted_at"] = m["deleted_at"]
            out.append(row)
        return {"songs": out}

    def delete_song(self, caller: Caller, song_id: str, force: bool = False, note: str = "") -> dict:
        """Soft delete a whole song: hidden from Library, rotation, renders and the DJ's lists; an operator can restore it.
        Refused while any revision is queued or on air. Refused when any revision is cleared for air unless force=true."""
        if self.station is None:
            return {"error": "station_not_running"}
        if self.lib.meta(song_id) is None:
            return {"error": "no_such_song"}
        cleared = [r for r in self.lib.revisions(song_id) if self.lib.is_cleared(song_id, r)]
        if cleared and not force:
            return {"error": "cleared", "cleared_revisions": cleared,
                    "message": "that song has cleared revisions an operator approved for air; pass force=true to delete it anyway"}
        note = ("forced over clearance: " + note) if cleared else note
        code, body = self.station.delete_song(song_id, caller.tag, note[:500], forced=bool(cleared))
        return body if code == 200 else {**body, "status": code}

    def delete_revision(self, caller: Caller, song_id: str, revision: int, force: bool = False, note: str = "") -> dict:
        """Soft delete one revision (a superseded or failing take): hidden everywhere, an operator can see it was deleted.
        Refused while that revision is queued or on air, when it is the song's last revision (use delete_song), and when it
        is cleared for air unless force=true."""
        if self.station is None:
            return {"error": "station_not_running"}
        if self.lib.meta(song_id) is None:
            return {"error": "no_such_song"}
        try:
            rev = int(revision)
        except (TypeError, ValueError):
            return {"error": "no_such_revision"}
        if rev not in self.lib.revisions(song_id):
            return {"error": "no_such_revision"}
        cleared = self.lib.is_cleared(song_id, rev)
        if cleared and not force:
            return {"error": "cleared", "message": "that revision is cleared for air; pass force=true to delete it anyway"}
        note = ("forced over clearance: " + note) if cleared else note
        code, body = self.station.delete_revision(song_id, rev, caller.tag, note[:500], forced=cleared)
        return body if code == 200 else {**body, "status": code}

    def get_song(self, caller: Caller, song_id: str, revision: int | None = None, include_deleted: bool = False) -> dict:
        """A revision's source files, provenance, author and clearance. A deleted song answers error=deleted
        unless include_deleted is true."""
        m = self.lib.meta(song_id)
        if m is None:
            return {"error": "no_such_song"}
        if m.get("deleted_at") and not include_deleted:
            return {"error": DELETED, "message": DELETED_MSG}
        rev = int(m["current_revision"] if revision is None else revision)
        info = self.lib.revision_info(song_id, rev)
        if info is None or (self.lib.is_revision_deleted(song_id, rev) and not include_deleted):
            return {"error": "no_such_revision"}
        d, files = self.lib.revision_dir(song_id, rev), {}
        for p in sorted(d.rglob("*")):
            if p.is_file() and p.name not in ("revision.json",) and p.stat().st_size <= MAX_SOURCE_BYTES:
                files[str(p.relative_to(d))] = p.read_text(errors="replace")
        return {"song_id": song_id, "revision": rev, "meta": m, "revision_info": info, "files": files,
                "cleared": self.lib.is_cleared(song_id, rev), "renders": self.lib.renders(song_id, rev),
                "render": self._render_status(song_id, rev)}

    def _render_status(self, song_id: str, rev: int) -> dict:
        """The newest render job of this revision: state and, when it failed, why (renders is empty then)."""
        job = self.jobs.latest(song_id, rev) if hasattr(self.jobs, "latest") else None
        if job is None:
            return {"state": "none"}
        out = {"state": job["state"], "job_id": job["id"], "requested_by": job["requested_by"]}
        if job["state"] == "failed":
            out.update(reason=job["reason"], limit_hit=job["limit_hit"])
        return out

    def _tripwire(self, files, meta) -> None:
        """A generated re-creation carries a marker line. Copying its code into a song that is not itself a re-creation is the
        easy way round the licence gate, so it is refused (a tripwire for accidents: it stops carelessness, not intent)."""
        from dj.reverse.jobs import TRIPWIRE
        if meta is not None and meta.get("reverse") is not None:
            return
        if any(isinstance(t, str) and TRIPWIRE in t for t in (files or {}).values()):
            raise ValueError("this code was generated as a re-creation of someone's recording and is private by rule: "
                             "write your own song instead of copying it (revise the re-creation song itself if you want to edit it)")

    # -- audio to draft song (card 4415bf3b) -----------------------------------
    def submit_audio_analysis(self, caller: Caller, file: str, title: str, licence: str | None = None,
                              licence_note: str | None = None) -> dict:
        """Analyse an audio file the operator put in the inbox (WAV or MP3, 60 s to 10 min, up to 64 MB) and write a draft Python
        song that sketches it: tempo, key, sections, chords, bass, drums and a rough low-confidence melody (not note for note).
        file = the name in /data/reverse/inbox (or uploaded with PUT /reverse/inbox/<name>). licence = the licence the OPERATOR
        stated for this material (own work, CC0, ...); leave it out when none was stated. The song is a private draft: it is
        never auto-cleared and never airs without a person's Clear, and a person cannot clear it at all with no licence stated.
        Returns {analysis_id, state}; poll get_audio_analysis."""
        if self.reverse is None:
            return {"error": "unavailable", "message": "audio analysis is not running"}
        j = self.reverse.submit(file, title, licence, licence_note, caller.tag)
        return {"analysis_id": j["id"], "state": j["state"], "file": j["file"], "licence_stated": bool(j["licence"])}

    def get_audio_analysis(self, caller: Caller, analysis_id: int, wait_s: int = 0, detail: bool = False) -> dict:
        """State of an audio analysis (queued, running, done, failed). Done: the new song_id and revision (render it with the
        usual tools) and a summary of the analysis; detail=true adds the chords, bass roots and sections. wait_s (up to 120)
        blocks until it finishes."""
        if self.reverse is None:
            return {"error": "unavailable"}
        w = max(0, min(int(wait_s), WAIT_MAX_S))
        j = self.reverse.wait(int(analysis_id), w) if w else self.reverse.get(int(analysis_id))
        return self._analysis_view(j, detail) if j else {"error": "no_such_analysis"}

    def list_audio_analyses(self, caller: Caller) -> dict:
        """The most recent audio analyses (newest first) with their state and the song each produced."""
        if self.reverse is None:
            return {"analyses": []}
        return {"analyses": [self._analysis_view(j, False) for j in self.reverse.list_jobs(20)]}

    @staticmethod
    def _analysis_view(j: dict, detail: bool) -> dict:
        out = {k: j[k] for k in ("id", "state", "file", "title", "reason", "song_id", "revision", "wall_time_s") if k in j}
        out["analysis_id"] = out.pop("id")
        out["licence_stated"] = bool(j.get("licence"))
        a = j.get("analysis")
        if a:
            out["summary"] = {k: a.get(k) for k in ("bpm", "key", "n_bars", "duration_s", "melody_confidence", "section_starts")}
            if detail:
                out["detail"] = {k: a.get(k) for k in ("chords", "bass_roots", "drums", "notes")}
        return out

    def _song_doc(self, engine: str, song_id: str, title: str, entry: str, params, seed, extra=None) -> dict:
        doc = {"id": song_id, "title": str(title)[:120], "engine": engine, "entry": entry,
               "params": params if isinstance(params, dict) else {}, "seed": seed}
        doc.update(extra or {})
        return doc

    def create_song(self, caller: Caller, engine: str, title: str, files: dict[str, str] | None = None,
                    params: dict | None = None, seed: int | None = None, provenance: dict | None = None, note: str = "",
                    entry: str | None = None, song_id: str | None = None, tool: dict | None = None,
                    inputs: list[dict] | None = None) -> dict:
        """Create a song (revision 1). engine: csound, python, scsynth, sonicpi, strudel (files = {name: source text}) or tool
        (tool = {id, revision}, optional inputs = [{song_id, revision}] of CLEARED revisions, params;
        a generator tool needs no inputs). It never airs until an operator clears it."""
        if engine != "tool" and engine not in ENGINES:
            raise ValueError("engine must be csound, python, scsynth, sonicpi, strudel or tool")
        self._tripwire(files, None)
        sid = libmod.check_slug(song_id or slugify(title), "song id")
        if not song_id:
            base, n = sid, 2
            while self.lib.meta(sid) is not None:
                sid, n = f"{base}-{n}", n + 1
        seed = int(seed) if seed is not None else int(hashlib.sha256(sid.encode()).hexdigest()[:8], 16)
        prov = _provenance(provenance)
        if engine == "tool":
            if not tool:
                raise ValueError("a tool song needs tool={id, revision}; inputs=[{song_id, revision}] of cleared songs is optional "
                                 "(omit it or pass [] for a generator tool that synthesises from nothing)")
            info = self.lib.create_tool_song({"id": sid, "title": str(title)[:120], "seed": seed}, tool, inputs, params or {},
                                             caller.author, prov, note=note)
        else:
            f = _files(files)
            if engine in ("strudel", "sonicpi"):     # persisted, so the render fallback never changes a stored revision's length
                params = {"seconds": DEFAULT_STRUDEL_SECONDS, **(params or {})}
            info = self.lib.create_song(self._song_doc(engine, sid, title, _entry(engine, f, entry), params, seed), f,
                                        caller.author, prov, note=note)
        auto = self._autorender(sid, info["revision"])
        return {"song_id": sid, "revision": info["revision"], "source_sha256": info["source_sha256"], "cleared": False,
                "render": auto,
                "next": ("a render job was queued automatically: wait_render(job_id) for the checks"
                         if auto.get("submitted") else "render it with render(song_id, revision)")
                        + "; an operator clears it in Library before it can air"}

    def add_revision(self, caller: Caller, song_id: str, files: dict[str, str], params: dict | None = None,
                     seed: int | None = None, provenance: dict | None = None, note: str = "", title: str | None = None,
                     entry: str | None = None) -> dict:
        """Add a new revision of a non-tool song. The new revision is uncleared whatever the old one was."""
        m = self.lib.meta(song_id)
        if m is None:
            return {"error": "no_such_song"}
        if m["engine"] == "tool":
            return {"error": "tool_song", "message": "create a new tool song instead of revising one"}
        self._tripwire(files, m)
        cur = self.lib.revision_info(song_id, m["current_revision"]) or {}
        f = _files(files)
        doc = self._song_doc(m["engine"], song_id, title or m["title"], _entry(m["engine"], f, entry),
                             params if params is not None else cur.get("params", {}),
                             int(seed) if seed is not None else cur.get("seed", 0))
        info = self.lib.add_revision(song_id, doc, f, caller.author, (_provenance(provenance) if provenance else _provenance(cur.get("provenance"), inherited=True)), note=note)
        return {"song_id": song_id, "revision": info["revision"], "source_sha256": info["source_sha256"], "cleared": False,
                "render": self._autorender(song_id, info["revision"])}

    def _autorender(self, song_id: str, revision: int) -> dict:
        """Queue the render of a revision that was just written (see renderjobs.auto_submit). Never fails the write."""
        try:
            return self.jobs.auto_submit(song_id, int(revision))
        except Exception as e:      # the song is already saved; a render can still be started by hand
            return {"submitted": False, "skipped": f"{type(e).__name__}: {e}"}

    def list_tools(self, caller: Caller) -> dict:
        """Stored music tools with their current revision."""
        return {"tools": [{"id": t, "title": (self.lib.tool_meta(t) or {}).get("title"),
                           "current_revision": (self.lib.tool_meta(t) or {}).get("current_revision")} for t in self.lib.tool_ids()]}

    def get_tool(self, caller: Caller, tool_id: str, revision: int | None = None) -> dict:
        """A tool revision's source (tool.py) and description."""
        m = self.lib.tool_meta(tool_id)
        if m is None:
            return {"error": "no_such_tool"}
        rev = int(m["current_revision"] if revision is None else revision)
        info = self.lib.tool_revision_info(tool_id, rev)
        if info is None:
            return {"error": "no_such_revision"}
        d = self.lib.tool_revision_dir(tool_id, rev)
        return {"tool_id": tool_id, "revision": rev, "meta": m, "revision_info": info,
                "files": {n: (d / n).read_text(errors="replace") for n in ("tool.py", "tool.json") if (d / n).is_file()}}

    def create_tool(self, caller: Caller, id: str, title: str, source: str, description: str = "", note: str = "") -> dict:
        """Store a reusable music tool: a Python program run only in the sandbox as the render of a tool song.
        It is called as: tool.py --params params.json --inputs inputs.json --out raw.wav --seed N --soundfont sf2."""
        if not isinstance(source, str) or len(source.encode()) > MAX_SOURCE_BYTES:
            raise ValueError("source must be text under 256 KB")
        info = self.lib.create_tool(libmod.check_slug(id, "tool id"), title, source.encode(), caller.author, description, note)
        return {"tool_id": id, "revision": info["revision"], "source_sha256": info["source_sha256"]}

    def add_tool_revision(self, caller: Caller, tool_id: str, source: str, title: str | None = None,
                          description: str = "", note: str = "") -> dict:
        """A new revision of a tool. Songs already made keep the revision they pinned. A tool has no audio of its
        own: nothing renders until a tool song uses this revision (that song is then rendered automatically)."""
        if not isinstance(source, str) or len(source.encode()) > MAX_SOURCE_BYTES:
            raise ValueError("source must be text under 256 KB")
        info = self.lib.add_tool_revision(tool_id, source.encode(), caller.author, title, description, note)
        return {"tool_id": tool_id, "revision": info["revision"], "source_sha256": info["source_sha256"]}

    # -- render -------------------------------------------------------------------
    def render(self, caller: Caller, song_id: str, revision: int | None = None) -> dict:
        """Start a sandboxed render job and return its id. Use wait_render to block until it finishes."""
        m = self.lib.meta(song_id)
        if m is None:
            return {"error": "no_such_song"}
        if m.get("deleted_at"):
            return {"error": DELETED, "message": DELETED_MSG}
        rev = int(m["current_revision"] if revision is None else revision)
        if rev not in self.lib.revisions(song_id):
            return {"error": "no_such_revision"}
        return self.jobs.submit(song_id, rev, caller.tag)

    def wait_render(self, caller: Caller, job_id: int, timeout_s: int = 60) -> dict:
        """Block (up to 120 s) until the render job is done or failed, then return it. Saves polling."""
        t = max(1, min(int(timeout_s), WAIT_MAX_S))
        return self.jobs.wait(int(job_id), t) or {"error": "no_such_job"}

    def get_render(self, caller: Caller, job_id: int) -> dict:
        """A render job: state (queued, running, done, failed), reason and the limit that stopped it."""
        return self.jobs.get(int(job_id)) or {"error": "no_such_job"}

    # -- the DJ's own channel -------------------------------------------------------
    def post_activity(self, caller: Caller, text: str) -> dict:
        """Put a line in the station activity feed (what the DJ is doing)."""
        return self.station.post_activity("dj", {"text": str(text)[:500], "by": caller.tag})

    def update_request(self, caller: Caller, id: int, state: str | None = None, message: str | None = None,
                       result: dict | None = None) -> dict:
        """Report on an operator request: state working, done or failed; a message; result {songs: [{song_id, revision}], lineup, note}."""
        return self.requests.update(int(id), state, message, result)

    def save_dj_note(self, caller: Caller, session: str, text: str) -> dict:
        """Add a dated entry to the DJ's notes for a session; earlier entries are kept. They live in the library and are mirrored."""
        if not isinstance(text, str) or len(text.encode()) > MAX_SOURCE_BYTES:
            raise ValueError("text must be under 256 KB")
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.lib.append_note(session, f"## {stamp}\n\n{text.rstrip()}\n", MAX_SOURCE_BYTES)
        return {"session": session, "saved": True}

    def get_dj_notes(self, caller: Caller, session: str | None = None) -> dict:
        """Read one session's notes, or list the sessions that have notes."""
        if session:
            t = self.lib.read_note(session)
            return {"session": session, "text": t} if t is not None else {"error": "no_such_note"}
        d = Path(self.lib.root) / "dj-notes"
        return {"sessions": sorted(p.stem for p in d.glob("*.md")) if d.is_dir() else []}

    # -- the music reference library (read-only, ships in the image) -------------------------------
    def get_music_reference(self, caller: Caller, topic: str | None = None, section: str | None = None) -> dict:
        """Read the music reference library. No topic: the index (rules, how to use it, every topic). topic: a style
        (deep-house, trap, ... or styles/<name>), an engine cookbook (cookbook/strudel|python|csound|scsynth|sonicpi), a style's
        listening references (references/<name>) or a tested program (snippets/<engine>/<topic>.<ext>). section: one
        "## " heading of a note (e.g. Drums, Arrangement, bass) to keep the answer short. Learn technique; never copy."""
        return knowledge.read(topic, section)


TOOLS = ("submit_audio_analysis", "get_audio_analysis", "list_audio_analyses", "get_station", "get_activity", "queue_song", "queue_lineup", "save_lineup", "remove_from_queue", "list_songs",
         "get_song", "delete_song", "delete_revision", "create_song", "add_revision", "list_tools", "get_tool", "create_tool", "add_tool_revision", "render",
         "wait_render", "get_render", "post_activity", "update_request", "save_dj_note", "get_dj_notes",
         "get_music_reference")
