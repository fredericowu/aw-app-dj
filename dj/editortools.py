"""The song editor agent's tools: exactly nine, served on their own MCP server (port 8082, gateway upstream `dj-editor`).

What this class has is what the editor can do. It is built from the library, the render jobs and the editor chat, and NEVER
from the station: there is no queue, lineup, delete, clear, revoke or air method here to register, not even by mistake.
Every save goes through dj.edits.save_edit (a new, uncleared, immutable revision); it is accepted only for the song of the
editor turn in flight, which comes from the app's own chat state, never from a header (port 8082 is reachable from the app
network and the caller headers can be forged there, see dj/djtools.py).

No `from __future__ import annotations` here: the MCP SDK builds each tool's schema from the real annotations.
"""
from dj import edits, knowledge, taste
from dj import library as libmod
from dj.djtools import DELETED, DELETED_MSG, MAX_SOURCE_BYTES, WAIT_MAX_S, Caller

EDITOR_TOOLS = ("list_songs", "get_song", "save_revision", "render", "wait_render", "get_render", "get_feedback",
                "get_music_reference", "get_taste_profile")
SLUG = "dj-editor"
NO_TURN = {"error": "no_editor_turn", "message": "You can only edit the song of the operator message you are answering."}


class EditorTools:
    def __init__(self, lib, jobs, chat):
        self.lib, self.jobs, self.chat = lib, jobs, chat

    def _turn_song(self) -> str | None:
        t = self.chat.turn() if self.chat is not None else None
        return t["song_id"] if t else None

    def _refuse_other(self, song_id: str) -> dict | None:
        mine = self._turn_song()
        if mine is None:
            return dict(NO_TURN)
        if song_id != mine:
            return {"error": "wrong_song", "message": f"This turn is about {mine}; you cannot touch {song_id}."}
        return None

    def list_songs(self, caller: Caller) -> dict:
        """Every song with its current revision, engine and revisions. Deleted songs are left out."""
        out = []
        for sid in self.lib.live_song_ids():
            m = self.lib.meta(sid) or {}
            out.append({"id": sid, "title": m.get("title"), "engine": m.get("engine"),
                        "current_revision": m.get("current_revision"), "revisions": self.lib.revisions(sid)})
        return {"songs": out}

    def get_song(self, caller: Caller, song_id: str, revision: int | None = None) -> dict:
        """A revision's source files, parameters, seed, author and render state. A song that re-creates someone
        else's audio can only be read when it is the song of this turn."""
        m = self.lib.meta(song_id)
        if m is None:
            return {"error": "no_such_song"}
        if m.get("deleted_at"):
            return {"error": DELETED, "message": DELETED_MSG}
        if m.get("reverse") is not None and song_id != self._turn_song():
            return {"error": "reverse_source", "message": "That song re-creates someone else's recording and is private: it cannot be read here."}
        rev = int(m["current_revision"] if revision is None else revision)
        info = self.lib.revision_info(song_id, rev)
        if info is None or self.lib.is_revision_deleted(song_id, rev):
            return {"error": "no_such_revision"}
        d, files = self.lib.revision_dir(song_id, rev), {}
        for p in sorted(d.rglob("*")):
            if p.is_file() and p.name not in ("revision.json", "renders.json") and p.stat().st_size <= MAX_SOURCE_BYTES:
                files[str(p.relative_to(d))] = p.read_text(errors="replace")
        return {"song_id": song_id, "revision": rev, "meta": m, "revision_info": info, "files": files,
                "cleared": self.lib.is_cleared(song_id, rev), "render": self._render_status(song_id, rev)}

    def _render_status(self, song_id: str, rev: int) -> dict:
        job = self.jobs.latest(song_id, rev) if hasattr(self.jobs, "latest") else None
        if job is None:
            return {"state": "none"}
        out = {"state": job["state"], "job_id": job["id"]}
        if job["state"] == "failed":
            out.update(reason=job["reason"], limit_hit=job["limit_hit"])
        return out

    def save_revision(self, caller: Caller, song_id: str, base_revision: int, note: str, files: dict[str, str] | None = None,
                      remove: list[str] | None = None, params: dict | None = None, seed: int | None = None,
                      title: str | None = None, borrowed_from: list[dict] | None = None) -> dict:
        """Save an edit of revision base_revision of the song of this turn as a NEW revision: send only the files you
        change (the others are kept as they are), `remove` to drop a file. It is never cleared: a person clears it. A
        render is queued automatically; use wait_render for the result."""
        if (refused := self._refuse_other(song_id)) is not None:
            return refused
        if isinstance(base_revision, bool) or not isinstance(base_revision, int):
            raise ValueError("base_revision must be the revision number you edited")
        author = {"kind": "agent", "slug": SLUG, "run_id": caller.run_id or "unknown"}      # the slug is ours, never a header's
        return edits.save_edit(self.lib, self.jobs, song_id, base_revision, files, remove, params, seed, title, note, author,
                               borrowed_from)

    def render(self, caller: Caller, song_id: str, revision: int | None = None) -> dict:
        """Start a sandboxed render of a revision of the song of this turn and return its job. Use wait_render for the result."""
        if (refused := self._refuse_other(song_id)) is not None:
            return refused
        m = self.lib.meta(song_id)
        if m is None:
            return {"error": "no_such_song"}
        if m.get("deleted_at"):
            return {"error": DELETED, "message": DELETED_MSG}
        rev = int(m["current_revision"] if revision is None else revision)
        if rev not in self.lib.revisions(song_id):
            return {"error": "no_such_revision"}
        return self.jobs.submit(song_id, rev, f"{SLUG}:{caller.run_id or 'unknown'}")

    def wait_render(self, caller: Caller, job_id: int, timeout_s: int = 60) -> dict:
        """Block (up to 120 s) until the render job is done or failed, then return it (state, reason, limit hit)."""
        t = max(1, min(int(timeout_s), WAIT_MAX_S))
        return self.jobs.wait(int(job_id), t) or {"error": "no_such_job"}

    def get_render(self, caller: Caller, job_id: int) -> dict:
        """A render job: state (queued, running, done, failed), reason and the limit that stopped it."""
        return self.jobs.get(int(job_id)) or {"error": "no_such_job"}

    def get_feedback(self, caller: Caller, song_id: str) -> dict:
        """The operator's likes and dislikes of this song (whole revision or one element, with a time range and a note),
        oldest first; a retraction is a later line pointing at the label it retracts. Read this before you edit."""
        libmod.check_slug(song_id, "song id")
        if self.lib.meta(song_id) is None:
            return {"error": "no_such_song"}
        return {"song_id": song_id, "feedback": self.lib.feedback(song_id)}

    def get_taste_profile(self, caller: Caller) -> dict:
        """What the operator likes and dislikes, as counts only: per engine, measured tempo band, measured key and element, from
        their stars and like/dislike labels (one vote per person per revision, retractions netted out). No names, notes or
        titles. Below a minimum number of votes it answers enough=false: then do not assume a taste. Read-only."""
        return taste.profile(self.lib)

    def get_music_reference(self, caller: Caller, topic: str | None = None, section: str | None = None) -> dict:
        """Read the music reference library. No topic: the index. topic: a style, an engine cookbook (cookbook/strudel,
        cookbook/python, ...) or a tested snippet; section: one "## " heading of a note. Learn technique; never copy."""
        return knowledge.read(topic, section)
